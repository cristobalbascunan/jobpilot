import asyncio

import httpx
import pytest

from app.ai.extraction import extract
from app.collectors.ashby import AshbyCollector
from app.collectors.base import CollectorError
from app.collectors.greenhouse import GreenhouseCollector
from app.collectors.lever import LeverCollector
from app.enums import EmploymentType, RemoteType, SpainEligibility


def fetch(collector_class, payload, identifier="acme", status=200, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(str(request.url))
        return httpx.Response(status, json=payload)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await collector_class(client, backoff=0).fetch(identifier)

    return asyncio.run(run())


def test_greenhouse_unescapes_html():
    [job] = fetch(
        GreenhouseCollector,
        {
            "jobs": [
                {
                    "id": 7,
                    "title": "Data Engineer",
                    "absolute_url": "https://x.test/7",
                    "content": "&lt;p&gt;Python &amp;amp; SQL&lt;/p&gt;",
                    "location": {"name": "Remote, Spain"},
                    "first_published": "2026-12-01T10:00:00-05:00",
                }
            ]
        },
    )
    assert job.external_id == "7"
    assert extract(job).description == "Python & SQL"
    assert extract(job).spain_eligibility is SpainEligibility.CONFIRMED


def test_lever_eu_host_and_structured_fields():
    seen = []
    [job] = fetch(
        LeverCollector,
        [
            {
                "id": "abc",
                "text": "Backend Engineer",
                "hostedUrl": "https://x.test/abc",
                "country": "ES",
                "workplaceType": "remote",
                "createdAt": 1792166157979,
                "categories": {"location": "Europe", "commitment": "Full-time"},
                "salaryRange": {"currency": "EUR", "interval": "per-year-salary", "min": 38000, "max": 45000},
            }
        ],
        identifier="eu:acme",
        seen=seen,
    )
    assert seen[0].startswith("https://api.eu.lever.co/v0/postings/acme")
    assert job.remote_hint is RemoteType.FULLY_REMOTE
    assert job.employment_hint is EmploymentType.UNKNOWN  # full-time is not the same as permanent
    assert (job.salary_min, job.salary_max) == (38000, 45000)


def test_ashby_reads_every_location_and_salary():
    [job] = fetch(
        AshbyCollector,
        {
            "jobs": [
                {
                    "id": "1",
                    "title": "AI Engineer",
                    "jobUrl": "https://x.test/1",
                    "location": "Germany",
                    "secondaryLocations": [{"location": "Spain"}],
                    "workplaceType": "Remote",
                    "employmentType": "FullTime",
                    "compensation": {
                        "summaryComponents": [
                            {
                                "compensationType": "Salary",
                                "interval": "1 YEAR",
                                "currencyCode": "EUR",
                                "minValue": 50000,
                                "maxValue": 60000,
                            }
                        ]
                    },
                },
                {"id": "2", "title": "Hidden", "jobUrl": "https://x.test/2", "isListed": False},
            ]
        },
    )
    assert job.locations == ["Germany", "Spain"]
    assert extract(job).spain_eligibility is SpainEligibility.CONFIRMED
    assert job.salary_max == 60000


def test_errors_are_raised_not_returned_as_empty():
    with pytest.raises(CollectorError):
        fetch(GreenhouseCollector, {"error": "no"}, status=404)
    with pytest.raises(CollectorError):
        fetch(GreenhouseCollector, {"unexpected": True})


@pytest.mark.parametrize("identifier", ["../etc", "a/b", "a?x=1", ""])
def test_identifier_cannot_change_the_request(identifier):
    with pytest.raises(CollectorError):
        fetch(GreenhouseCollector, {"jobs": []}, identifier=identifier)
