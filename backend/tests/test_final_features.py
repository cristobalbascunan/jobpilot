import asyncio
import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from app.collectors.base import CollectorError
from app.collectors.boards import InfoJobsCollector
from app.collectors.detect import match
from app.collectors.pages import CareersPageCollector, SuccessFactorsCollector
from app.collectors.workday import SPAIN, WorkdayCollector
from app.core import config
from app.enums import EmploymentType, RemoteType, SourceType
from app.local import LocalSettings, single_collection, suggest_cv
from app.models import Company, Job
from app.modules.documents.letter import language_of
from app.modules.jobs.ingest import ingest_source, mark_duplicates
from tests.factories import make_source, raw


def fetch(collector_class, identifier, handler):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await collector_class(client, backoff=0).fetch(identifier)

    return asyncio.run(run())


def test_workday_filters_by_spain_and_reads_remote_type():
    bodies = []

    def handler(request):
        if request.method == "POST":
            bodies.append(json.loads(request.content))
            return httpx.Response(
                200,
                json={
                    "jobPostings": [
                        {"title": "Python Developer", "externalPath": "/job/a"},
                        {"title": "Data Engineer", "externalPath": "/job/gone"},
                    ],
                    "facets": [
                        {
                            "facetParameter": "group",
                            "values": [{"facetParameter": "locationCountry", "values": [{"id": SPAIN}]}],
                        }
                    ],
                },
            )
        if request.url.path.endswith("gone"):
            return httpx.Response(404)
        return httpx.Response(
            200,
            json={
                "jobPostingInfo": {
                    "id": "1",
                    "jobReqId": "R1",
                    "title": "Python Developer",
                    "externalUrl": "https://x.test/1",
                    "location": "MADRID",
                    "country": {"descriptor": "Spain"},
                    "remoteType": "Full Remote",
                }
            },
        )

    [job] = fetch(WorkdayCollector, "acme.wd3/Careers", handler)
    assert bodies[1]["appliedFacets"] == {"locationCountry": [SPAIN]}
    assert job.remote_hint is RemoteType.FULLY_REMOTE


def test_successfactors_reads_the_posting():
    listing = '<a href="/search/">s</a><a href="/job/Madrid-Python-Developer/123/">x</a>'
    page = """<h1><span itemprop="title">Python Developer</span></h1>
      <meta itemprop="addressLocality" content="Madrid"><meta itemprop="addressCountry" content="ES">
      <meta itemprop="datePosted" content="Mon Dec 21 02:00:00 UTC 2026">
      <span itemprop="description" class="x"><p>Python y SQL</p></span><footer>pie</footer>"""
    [job] = fetch(
        SuccessFactorsCollector,
        "jobs.acme.test",
        lambda r: httpx.Response(200, text=page if "/job/" in r.url.path else listing),
    )
    assert (job.external_id, job.locations) == ("123", ["Madrid", "ES"])
    assert "Python y SQL" in job.description_html and "pie" not in job.description_html
    assert job.published_at.day == 21


def test_careers_page_fails_loudly_when_the_layout_changes():
    with pytest.raises(CollectorError):
        fetch(CareersPageCollector, "hiberus", lambda r: httpx.Response(200, text="<p>nuevo</p>"))


def test_infojobs_needs_credentials_and_parses(monkeypatch):
    def handler(request):
        assert request.headers["authorization"].startswith("Basic ")
        if request.url.path.endswith("/offer"):
            return httpx.Response(
                200,
                json={
                    "totalPages": 1,
                    "offers": [
                        {
                            "id": "abc",
                            "title": "Python Developer",
                            "link": "https://x.test/abc",
                            "author": {"name": "Acme"},
                            "province": {"value": "Madrid"},
                            "contractType": {"value": "Contrato indefinido"},
                            "experienceMin": {"value": "Al menos 3 años"},
                        }
                    ],
                },
            )
        return httpx.Response(200, json={"description": "Python y FastAPI"})

    with pytest.raises(CollectorError, match="credentials"):
        fetch(InfoJobsCollector, "spain", handler)
    monkeypatch.setenv("INFOJOBS_CLIENT_ID", "id")
    monkeypatch.setenv("INFOJOBS_CLIENT_SECRET", "secret")
    config.get_settings.cache_clear()
    try:
        [job] = fetch(InfoJobsCollector, "spain", handler)
    finally:
        monkeypatch.undo()
        config.get_settings.cache_clear()
    assert (job.company, job.employment_hint) == ("Acme", EmploymentType.PERMANENT)
    assert "Python y FastAPI" in job.description_text


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://job-boards.greenhouse.io/cabify/jobs/1", ("GREENHOUSE", "cabify")),
        ("https://jobs.eu.lever.co/acme/abc", ("LEVER", "eu:acme")),
        ("https://acme.wd3.myworkdayjobs.com/es-ES/Careers/job/x", ("WORKDAY", "acme.wd3/Careers")),
        ("https://acme.teamtailor.com/jobs", ("TEAMTAILOR", "acme")),
        ("https://careers.smartrecruiters.com/Devoteam", ("SMARTRECRUITERS", "Devoteam")),
        ("https://example.test/jobs", None),
    ],
)
def test_detects_the_hiring_system(url, expected):
    assert match(url) == expected


def test_board_jobs_keep_their_own_company_and_are_not_closed_early(db):
    source = make_source(db)
    ingest_source(db, source, [raw("1", company="Beta"), raw("2", company="beta ")], complete=False)
    assert {job.company.name for job in db.query(Job)} == {"Beta"}
    assert ingest_source(db, source, [raw("1", company="Beta")], complete=False).closed == 0
    old = db.query(Job).filter_by(external_id="2").one()
    old.last_seen_at -= timedelta(days=30)
    assert ingest_source(db, source, [raw("1", company="Beta")], complete=False).closed == 1
    assert db.query(Company).count() == 2


def test_letter_only_claims_professional_skills(desktop):
    client, headers = desktop
    body = {
        "company": "Acme",
        "title": "Desarrollador Backend Python",
        "description": "Buscamos una persona para el equipo con experiencia en Python, FastAPI, Scrum y MongoDB.",
    }
    job_id = client.post("/local/jobs", json=body, headers=headers).json()["id"]
    url = f"/api/v1/jobs/{job_id}/cover-letter"
    letter = client.get(url, headers=headers).json()
    assert letter["language"] == "es" and not letter["saved"]
    opening = letter["text"].split("\n\n")[1]
    assert "Python" in opening and "MongoDB" not in opening
    assert "No he trabajado con MongoDB, y" in letter["text"]
    client.put(url, json={"language": "es", "text": "Mi carta"}, headers=headers)
    assert client.get(url, headers=headers).json()["text"] == "Mi carta"
    assert client.get(url + "?fresh=true", headers=headers).json()["text"] != "Mi carta"
    assert client.get(url + "?language=en", headers=headers).json()["text"].startswith("Hello")


def test_editing_a_profile_rescores(desktop):
    client, headers = desktop
    client.post(
        "/local/jobs",
        headers=headers,
        json={
            "company": "Acme",
            "title": "Python Developer",
            "location": "Remote - Spain",
            "description": "Python, MongoDB and Django. 4 years of experience. 36.000€ - 38.000€",
        },
    )

    def top():
        return client.get("/api/v1/matches?min_score=0&include_rejected=true", headers=headers).json()[0][
            "match"
        ]  # noqa: E731

    before = top()
    profile = client.get("/api/v1/profiles", headers=headers).json()[0]
    change = {
        key: profile[key] for key in ("years_experience", "target_salary_min", "target_salary_max", "skills")
    }
    change["skills"].append({"skill": "MongoDB", "proficiency": "PROFESSIONAL", "evidence": ""})
    assert client.put(f"/api/v1/profiles/{profile['id']}", json=change, headers=headers).status_code == 200
    assert top()["score"] > before["score"]
    change["target_salary_min"] = 45000
    client.put(f"/api/v1/profiles/{profile['id']}", json=change, headers=headers)
    assert top()["outcome"] == "REJECT"
    change["skills"].append({"skill": "mongodb", "proficiency": "STUDIED", "evidence": ""})
    assert client.put(f"/api/v1/profiles/{profile['id']}", json=change, headers=headers).status_code == 422


def test_cv_choice_language_lock_and_settings(tmp_path):
    cvs = [Path(f"CV-X-{name}.pdf") for name in ("EN", "ES", "Backend-EN", "Backend-ES")]
    assert suggest_cv(cvs, "BACKEND_PYTHON", "es").name == "CV-X-Backend-ES.pdf"
    assert suggest_cv(cvs, "FULL_STACK_PYTHON", "en").name.startswith("CV-X-")
    cvs += [Path("CV-X-ATS-ES.pdf")]
    assert suggest_cv(cvs, "DATA_ENGINEERING", "es").name == "CV-X-ATS-ES.pdf"
    assert suggest_cv(cvs, "FULL_STACK_PYTHON", "en").name.startswith("CV-X-")
    assert suggest_cv([], "AI_LLM", "es") is None
    assert language_of("We are looking for a person to work with the team") == "en"
    with single_collection(tmp_path) as first, single_collection(tmp_path) as second:
        assert first and not second
    settings = LocalSettings(tmp_path)
    settings.write(cv_folder="C:/x")
    assert LocalSettings(tmp_path).read()["cv_folder"] == "C:/x"


def test_a_board_copy_points_to_the_company_posting(db):
    board = make_source(db, company="Himalayas", source_type=SourceType.HIMALAYAS, identifier="spain")
    own = make_source(db)
    ingest_source(db, board, [raw("b", company="Acme", locations=["Albania", "Spain"])], complete=False)
    ingest_source(db, own, [raw("a", locations=["Home based - EMEA"])])
    mark_duplicates(db)
    jobs = {job.external_id: job for job in db.query(Job)}
    assert jobs["b"].duplicate_of_id == jobs["a"].id and jobs["a"].duplicate_of_id is None
