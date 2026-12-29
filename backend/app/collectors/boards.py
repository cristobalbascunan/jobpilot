"""Boards with an official or public API that carry many companies."""

from datetime import UTC, datetime

import httpx

from app.collectors.base import Collector, CollectorError, RawJob, from_iso
from app.core.config import get_settings
from app.enums import EmploymentType, RemoteType

TOTAL = 60  # pages per board and run, shared by all the searches


class HimalayasCollector(Collector):
    complete = False
    URL = "https://himalayas.app/jobs/api/search"
    MAX_PAGES = 10

    async def fetch(self, identifier: str) -> list[RawJob]:
        jobs: dict[str, RawJob] = {}
        for query in self.scope.searches:
            for page in range(1, self.scope.pages(self.MAX_PAGES, TOTAL) + 1):
                data = await self.get_json(self.URL, {"q": query, "country": "ES", "page": page})
                if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
                    raise CollectorError("unexpected Himalayas response")
                jobs |= {item["guid"]: self._parse(item) for item in data["jobs"] if not self._expired(item)}
                if len(data["jobs"]) < data.get("limit", 20):
                    break
        return list(jobs.values())

    @staticmethod
    def _expired(item: dict) -> bool:
        return bool(item.get("expiryDate")) and item["expiryDate"] < datetime.now(UTC).timestamp()

    @staticmethod
    def _parse(item: dict) -> RawJob:
        kind = (item.get("employmentType") or "").lower()
        yearly = item.get("salaryPeriod") == "annual"
        return RawJob(
            external_id=item["guid"],
            title=item["title"],
            company=item.get("companyName"),
            url=item.get("applicationLink") or item["guid"],
            description_html=item.get("description") or "",
            # The search is limited to Spain; an empty list means anywhere.
            locations=item.get("locationRestrictions") or ["Worldwide"],
            remote_hint=RemoteType.FULLY_REMOTE,
            employment_hint=EmploymentType.CONTRACTOR if "contract" in kind else EmploymentType.UNKNOWN,
            salary_min=item.get("minSalary") if yearly else None,
            salary_max=item.get("maxSalary") if yearly else None,
            currency=item.get("currency") if yearly else None,
            published_at=datetime.fromtimestamp(item["pubDate"], UTC) if item.get("pubDate") else None,
        )


class JobicyCollector(Collector):
    complete = False

    async def fetch(self, identifier: str) -> list[RawJob]:
        data = await self.get_json("https://jobicy.com/api/v2/remote-jobs", {"count": 100, "geo": "spain"})
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise CollectorError("unexpected Jobicy response")
        return [self._parse(item) for item in data["jobs"]]

    @staticmethod
    def _parse(item: dict) -> RawJob:
        kinds = " ".join(item.get("jobType") or []).lower()
        yearly = item.get("salaryPeriod") == "yearly"
        return RawJob(
            external_id=str(item["id"]),
            title=item["jobTitle"],
            company=item.get("companyName"),
            url=item["url"],
            description_html=item.get("jobDescription") or "",
            locations=[item.get("jobGeo") or "Spain"],
            remote_hint=RemoteType.FULLY_REMOTE,
            employment_hint=EmploymentType.CONTRACTOR
            if "contract" in kinds or "freelance" in kinds
            else EmploymentType.UNKNOWN,
            salary_min=item.get("salaryMin") if yearly else None,
            salary_max=item.get("salaryMax") if yearly else None,
            currency=item.get("salaryCurrency") if yearly else None,
            published_at=from_iso(item.get("pubDate")),
        )


class InfoJobsCollector(Collector):
    """Official API. Needs the credentials of an application registered at developer.infojobs.net."""

    complete = False
    LIST = "https://api.infojobs.net/api/9/offer"
    DETAIL = "https://api.infojobs.net/api/7/offer/"
    MAX_PAGES = 3

    def auth(self) -> httpx.BasicAuth:
        settings = get_settings()
        if not (settings.infojobs_client_id and settings.infojobs_client_secret):
            raise CollectorError("InfoJobs credentials are missing; add them in Settings")
        return httpx.BasicAuth(settings.infojobs_client_id, settings.infojobs_client_secret)

    async def fetch(self, identifier: str) -> list[RawJob]:
        auth = self.auth()
        offers: dict[str, dict] = {}
        for query in self.scope.searches:
            for page in range(1, self.scope.pages(self.MAX_PAGES, TOTAL) + 1):
                data = await self.get_json(
                    self.LIST,
                    {
                        "q": query,
                        **({"teleworking": "solo-teletrabajo"} if self.scope.remote_only else {}),
                        "country": "espana",
                        "maxResults": 50,
                        "page": page,
                    },
                    auth=auth,
                )
                found = data.get("offers", data.get("items")) if isinstance(data, dict) else None
                if not isinstance(found, list):
                    raise CollectorError("unexpected InfoJobs response")
                offers |= {offer["id"]: offer for offer in found}
                if page >= int(data.get("totalPages") or 1):
                    break
        details = await self.details(
            [self.DETAIL + self.check_identifier(key) for key in offers], keep_missing=True, auth=auth
        )
        return [
            self._parse(offer, detail or {}, self.scope.remote_only)
            for offer, detail in zip(offers.values(), details, strict=True)
        ]

    @staticmethod
    def _parse(offer: dict, detail: dict, remote_only: bool) -> RawJob:
        def value(item) -> str:
            return (item.get("value") or "") if isinstance(item, dict) else ""

        contract = value(offer.get("contractType")).lower()
        kind = EmploymentType.UNKNOWN
        if "indefinido" in contract:
            kind = EmploymentType.PERMANENT
        elif "autónomo" in contract:
            kind = EmploymentType.CONTRACTOR
        elif "determinada" in contract or "temporal" in contract:
            kind = EmploymentType.FIXED_TERM
        experience = value(offer.get("experienceMin"))
        text = [
            offer.get("salaryDescription"),
            f"Experiencia mínima: {experience}" if experience else "",
            detail.get("description"),
            detail.get("minRequirements") or offer.get("requirementMin"),
        ]
        if detail.get("desiredRequirements"):
            text += ["Requisitos deseados (valorable)", detail["desiredRequirements"]]
        return RawJob(
            external_id=offer["id"],
            title=offer["title"],
            url=offer["link"],
            company=(offer.get("author") or {}).get("name"),
            description_text="\n".join(part for part in text if part),
            locations=[
                place for place in (offer.get("city"), value(offer.get("province")), "Spain") if place
            ],
            remote_hint=RemoteType.FULLY_REMOTE if remote_only else RemoteType.UNKNOWN,
            employment_hint=kind,
            published_at=from_iso(offer.get("published")),
        )
