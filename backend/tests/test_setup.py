import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import desktop as module
from app.ai import llm
from app.catalog import custom_folder, get_catalog
from app.core.database import get_db
from app.enums import SourceType
from app.models import Job, JobMatch, User
from app.modules.jobs.ingest import ingest_source
from app.workers.discovery import run_collection
from tests.factories import make_source, make_user, raw
from tests.test_pipeline import fetcher

PREFERENCES = {
    "full_name": "Alex Demo",
    "work_modes": ["FULLY_REMOTE", "HYBRID"],
    "contracts": ["PERMANENT"],
    "places": ["Valencia"],
    "languages": ["Spanish"],
    "currency": "EUR",
    "letters": {"es": {"about": "Llevo cinco años en marketing.", "closing": "", "roles": {}}},
}
SETUP = {
    "roles": [{"category": "MARKETING", "years_experience": 5}],
    "skills": [
        {"skill": "SEO", "proficiency": "PROFESSIONAL", "evidence": ""},
        {"skill": "Semrush", "proficiency": "PROFESSIONAL", "evidence": ""},
    ],
    "target_salary_min": 28000,
    "target_salary_max": 32000,
    "preferences": PREFERENCES,
}


@pytest.fixture
def new_user(db):
    db.add(User(email="me@localhost.local"))
    db.commit()
    app = module.create_app()
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app, headers={"X-JobPilot-Token": module.TOKEN})


@pytest.fixture
def own_roles():
    yield
    for path in custom_folder().glob("*.toml"):
        path.unlink()
    get_catalog.cache_clear()


def test_first_start_to_first_match(new_user):
    assert new_user.get("/local/status").json()["set_up"] is False
    assert {"MARKETING", "JAVA"} <= {role["key"] for role in new_user.get("/api/v1/roles").json()["roles"]}
    assert new_user.post("/api/v1/setup", json=SETUP).status_code == 201
    assert new_user.post("/api/v1/setup", json=SETUP).status_code == 409
    job = {
        "company": "Acme",
        "title": "Especialista SEO y Marketing",
        "location": "Valencia, Spain",
        "description": "Modalidad híbrida. Contrato indefinido. Buscamos SEO, Semrush y Python. 28.000€ - 32.000€",
    }
    new_user.post("/local/jobs", json=job)
    [match] = new_user.get("/api/v1/matches?min_score=0").json()
    assert match["match"]["profile_name"] == "Marketing Specialist / Manager"
    assert match["match"]["outcome"] == "PASS"
    assert "Semrush used professionally" in match["match"]["explanation"]["strengths"]  # not in our list
    letter = new_user.get(f"/api/v1/jobs/{match['job']['id']}/cover-letter").json()["text"]
    assert "Llevo cinco años en marketing." in letter and letter.endswith("Alex Demo")


@pytest.mark.parametrize(
    "change",
    [
        {"roles": []},
        {"roles": [{"category": "ASTRONAUT", "years_experience": 1}]},
        {"skills": [SETUP["skills"][0], {"skill": "seo", "proficiency": "STUDIED"}]},
        {"preferences": PREFERENCES | {"work_modes": []}},
        {"preferences": PREFERENCES | {"languages": ["Klingon"]}},
    ],
)
def test_bad_answers_save_nothing(new_user, change):
    assert new_user.post("/api/v1/setup", json=SETUP | change).status_code == 422
    assert new_user.get("/api/v1/profiles").json() == []


def test_a_role_of_your_own_finds_jobs_already_stored(new_user, own_roles):
    new_user.post("/api/v1/setup", json=SETUP)
    text = "Buscamos nutricionista con experiencia en consulta. Contrato indefinido. 100% teletrabajo."
    new_user.post(
        "/local/jobs", json={"company": "Acme", "title": "Dietista-Nutricionista", "description": text}
    )
    assert new_user.get("/api/v1/matches?min_score=0").json() == []
    role = {"name": "Nutricionista / Dietista", "titles": ["nutricionista*"], "searches": ["nutricionista"]}
    key = new_user.post("/api/v1/roles", json=role).json()["key"]
    assert (custom_folder() / f"{key.lower()}.toml").exists()
    body = {
        "category": key,
        "years_experience": 2,
        "target_salary_min": 20000,
        "target_salary_max": 25000,
        "skills": [],
    }
    profile = new_user.post("/api/v1/profiles", json=body).json()
    assert len(new_user.get("/api/v1/matches?min_score=0").json()) == 1
    assert new_user.post("/api/v1/profiles", json=body).status_code == 409
    assert new_user.delete(f"/api/v1/profiles/{profile['id']}").status_code == 204
    [last] = new_user.get("/api/v1/profiles").json()
    assert new_user.delete(f"/api/v1/profiles/{last['id']}").status_code == 409


def test_a_broken_role_file_does_not_stop_the_app(own_roles):
    custom_folder().mkdir(parents=True, exist_ok=True)
    (custom_folder() / "broken.toml").write_text('name = "X', encoding="utf-8")
    get_catalog.cache_clear()
    assert "MARKETING" in get_catalog().roles and "broken.toml" in get_catalog().problems[0]


def test_changing_preferences_rescores(desktop):
    client, headers = desktop
    text = "Modalidad híbrida. Contrato indefinido. Python y FastAPI."
    job = {"company": "Acme", "title": "Desarrollador Python", "location": "Madrid", "description": text}
    client.post("/local/jobs", json=job, headers=headers)
    url = "/api/v1/matches?min_score=0"
    assert client.get(url, headers=headers).json() == []
    preferences = client.get("/api/v1/preferences", headers=headers).json()
    assert preferences["work_modes"] == ["FULLY_REMOTE"]  # what an older database gets
    client.put("/api/v1/preferences", json=preferences | {"work_modes": ["HYBRID"]}, headers=headers)
    assert client.get(url, headers=headers).json()


def test_collectors_only_look_for_the_chosen_roles():
    scope = get_catalog().scope(["FINANCE"])
    assert scope.wanted("Senior Accountant") and not scope.wanted("Python Developer")
    assert "accountant" in scope.searches and "python" not in scope.searches
    assert scope.pages(10, 60) == 10
    assert get_catalog().scope(get_catalog().roles).pages(10, 60) < 5


def test_company_web_pages_are_never_sent_to_the_model(db, monkeypatch):
    make_user(db)
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    sent = []

    def record(title, *_):
        sent.append(title)
        raise ValueError("no answer")

    monkeypatch.setattr(llm, "call_openai", record)
    page = make_source(db, source_type=SourceType.CAREERS_PAGE, identifier="capitole")
    ingest_source(db, page, [raw("1", "Python Developer, page")])
    ingest_source(db, make_source(db), [raw("2", "Python Developer, board")])
    assert sent == ["Python Developer, board"]


def test_from_collection_to_application(db, desktop):
    client, headers = desktop
    make_source(db)
    run_collection(db, fetcher({"acme": [raw("1")]}))
    [first, *_] = client.get("/api/v1/matches", headers=headers).json()
    job_id = first["job"]["id"]
    assert first["job"]["source"] == "GREENHOUSE" and first["match"]["explanation"]["strengths"]
    query = {"q": "fastapi", "category": "BACKEND_PYTHON"}
    assert client.get("/api/v1/jobs", params=query, headers=headers).json()["total"] == 1
    assert client.get("/api/v1/jobs?q=cobol", headers=headers).json()["total"] == 0
    assert client.post("/api/v1/applications", json={"job_id": job_id}, headers=headers).status_code == 201
    assert client.post("/api/v1/applications", json={"job_id": job_id}, headers=headers).status_code == 409
    overview = client.get("/api/v1/analytics/overview", headers=headers).json()
    assert overview["active_jobs"] == 1 and overview["applications_by_status"] == {"INTERESTED": 1}
    client.patch(f"/api/v1/jobs/{job_id}", json={"dismissed": True}, headers=headers)
    assert client.get("/api/v1/matches", headers=headers).json() == []
    assert db.query(Job).count() == 1 and db.query(JobMatch).count() >= 1


CV = "Marketing specialist. SEO, Google Ads and postgres. Used Python for reports. " * 3


def word_file(text):
    with zipfile.ZipFile(file := io.BytesIO(), "w") as archive:
        archive.writestr("word/document.xml", f"<w:p><w:t>{text}</w:t></w:p><w:p><w:t>SEM</w:t></w:p>")
    return file.getvalue()


def test_skills_are_read_from_a_cv(new_user):
    url = "/api/v1/skills/from-cv"
    everything = new_user.post(url, content=CV.encode()).json()
    assert {"SEO", "Google Ads", "PostgreSQL", "Python"} <= set(everything)
    for_marketing = new_user.post(url + "?roles=MARKETING", content=word_file(CV)).json()
    assert {"SEO", "SEM", "Google Ads"} <= set(for_marketing) and "Python" not in for_marketing


@pytest.mark.parametrize("data", [b"", b"too short", b"%PDF-1.7 broken", b"PK broken", b"\0\1\2" * 200])
def test_a_cv_that_cannot_be_read_is_explained(new_user, data):
    answer = new_user.post("/api/v1/skills/from-cv", content=data)
    assert answer.status_code == 422 and len(answer.json()["detail"]) > 10


def test_wanted_skills_come_from_the_jobs_found(new_user):
    assert new_user.get("/api/v1/skills/wanted").json() == []
    new_user.post("/api/v1/setup", json=SETUP)
    job = {"company": "Acme", "location": "Remote - Spain", "title": "Marketing Specialist"}
    for company in ("Acme", "Beta"):
        text = "Fully remote in Spain. Requirements:\nSEO\nGoogle Ads and a permanent contract"
        new_user.post("/local/jobs", json=job | {"company": company, "description": text})
    wanted = new_user.get("/api/v1/skills/wanted").json()
    assert {"skill": "Google Ads", "jobs": 2} in wanted


def test_other_ways_to_write_a_skill_are_listed(new_user):
    assert new_user.get("/api/v1/roles").json()["also"]["postgres"] == "PostgreSQL"
