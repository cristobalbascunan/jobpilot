import asyncio

import httpx
import pytest

from app.ai.extraction import extract
from app.collectors.base import CollectorError
from app.collectors.feeds import PersonioCollector, TeamtailorCollector, WorkableCollector
from app.collectors.smartrecruiters import SmartRecruitersCollector
from app.enums import EmploymentType, RemoteType, SpainEligibility
from tests.factories import raw


def fetch(collector_class, handler):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await collector_class(client, backoff=0).fetch("acme")

    return asyncio.run(run())


def test_smartrecruiters_only_requests_technical_details():
    requested = []

    def handler(request):
        requested.append(request.url.path)
        if request.url.path.endswith("/postings"):
            return httpx.Response(
                200,
                json={
                    "content": [
                        {"id": "1", "name": "Desarrollador Python"},
                        {"id": "2", "name": "Recepcionista"},
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "id": "1",
                "name": "Desarrollador Python",
                "postingUrl": "https://x.test/1",
                "location": {"fullLocation": "Madrid, MD, Spain", "country": "es", "hybrid": True},
                "typeOfEmployment": {"id": "permanent"},
                "jobAd": {"sections": {"qualifications": {"title": "Requisitos", "text": "<p>Python</p>"}}},
            },
        )

    [job] = fetch(SmartRecruitersCollector, handler)
    assert len(requested) == 2
    assert (job.remote_hint, job.employment_hint) == (RemoteType.HYBRID, EmploymentType.PERMANENT)


def test_teamtailor_title_beats_the_remote_dropdown():
    xml = """<?xml version="1.0"?><rss xmlns:tt="https://teamtailor.com/locations"><channel><item>
      <title>Python Developer (100% remoto)</title><link>https://x.test/1</link><guid>g1</guid>
      <remoteStatus>hybrid</remoteStatus><description>&lt;p&gt;Python&lt;/p&gt;</description>
      <tt:locations><tt:location><tt:city>Madrid</tt:city><tt:country>Spain</tt:country></tt:location>
      </tt:locations></item></channel></rss>"""
    [job] = fetch(TeamtailorCollector, lambda request: httpx.Response(200, text=xml))
    assert job.remote_hint is RemoteType.FULLY_REMOTE
    assert job.locations == ["Madrid, Spain"]


def test_personio_and_workable():
    xml = """<workzag-jobs><position><id>9</id><name>AI Engineer</name><office>Remoto</office>
      <employmentType>permanent</employmentType><jobDescriptions><jobDescription><name>Tu perfil</name>
      <value>&lt;p&gt;Python&lt;/p&gt;</value></jobDescription></jobDescriptions></position></workzag-jobs>"""
    [job] = fetch(PersonioCollector, lambda request: httpx.Response(200, text=xml))
    assert job.url == "https://acme.jobs.personio.de/job/9"
    assert job.employment_hint is EmploymentType.PERMANENT
    payload = {
        "jobs": [
            {
                "shortcode": "A1",
                "title": "Data Engineer",
                "url": "https://x.test/a",
                "telecommuting": True,
                "locations": [{"city": "Barcelona", "country": "Spain"}],
            }
        ]
    }
    [job] = fetch(WorkableCollector, lambda request: httpx.Response(200, json=payload))
    assert job.remote_hint is RemoteType.FULLY_REMOTE


def test_xml_with_a_dtd_is_refused():
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]><workzag-jobs>&a;</workzag-jobs>'
    with pytest.raises(CollectorError):
        fetch(PersonioCollector, lambda request: httpx.Response(200, text=bomb))


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Trabajarás 100% en teletrabajo.", RemoteType.FULLY_REMOTE),
        ("Modalidad semipresencial.", RemoteType.HYBRID),
        ("Irás 1 día a la semana a la oficina.", RemoteType.HYBRID),
        ("Modalidad: híbrida", RemoteType.HYBRID),
    ],
)
def test_spanish_work_modes(text, expected):
    data = extract(
        raw(description_html=f"<p>{text}</p>", locations=["Madrid"], remote_hint=RemoteType.UNKNOWN)
    )
    assert data.remote_type is expected
    assert data.spain_eligibility is SpainEligibility.CONFIRMED


def test_desktop_refuses_calls_without_the_token_or_from_other_hosts(desktop):
    client, headers = desktop
    assert client.get("/api/v1/matches").status_code == 403
    assert client.post("/local/refresh").status_code == 403
    assert client.get("/", headers={"host": "evil.test"}).status_code == 400
    assert client.get("/api/v1/matches", headers=headers).status_code == 200


def test_desktop_scores_a_pasted_job(desktop):
    client, headers = desktop
    body = {
        "company": "Hiberus",
        "title": "Desarrollador Backend Python",
        "location": "Zaragoza",
        "description": "100% teletrabajo. Contrato indefinido. Python, FastAPI, SQL. 34.000€ - 40.000€",
    }
    for _ in range(2):  # pasting twice must not create a second job
        assert client.post("/local/jobs", json=body, headers=headers).status_code == 201
    [first, *rest] = client.get("/api/v1/matches?min_score=0", headers=headers).json()
    assert first["job"]["remote_type"] == "FULLY_REMOTE" and first["job"]["salary_max"] == 40000
    assert client.get("/api/v1/jobs", headers=headers).json()["total"] == 1
