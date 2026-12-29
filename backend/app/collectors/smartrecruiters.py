from app.collectors.base import Collector, CollectorError, RawJob, from_iso
from app.enums import EmploymentType, RemoteType


class SmartRecruitersCollector(Collector):
    """Spanish postings only. Of the hundreds a consultancy lists, only the relevant ones are opened."""

    URL = "https://api.smartrecruiters.com/v1/companies/{}/postings"
    PAGE = 100

    async def fetch(self, identifier: str) -> list[RawJob]:
        base = self.URL.format(self.check_identifier(identifier))
        listed: list[dict] = []
        for offset in range(0, 2000, self.PAGE):
            data = await self.get_json(base, {"country": "es", "limit": self.PAGE, "offset": offset})
            if not isinstance(data, dict) or not isinstance(data.get("content"), list):
                raise CollectorError("unexpected SmartRecruiters response")
            listed += data["content"]
            if len(data["content"]) < self.PAGE:
                break
        wanted = [
            f"{base}/{self.check_identifier(str(item['id']))}"
            for item in listed
            if self.scope.wanted(item.get("name", ""))
        ]
        return [self._parse(detail) for detail in await self.details(wanted)]

    @staticmethod
    def _parse(item: dict) -> RawJob:
        location = item.get("location") or {}
        sections = (item.get("jobAd") or {}).get("sections") or {}
        body = "".join(
            f"<h3>{section.get('title', '')}</h3>{section.get('text', '')}"
            for key in ("jobDescription", "qualifications", "additionalInformation")
            if (section := sections.get(key))
        )
        remote = RemoteType.UNKNOWN  # both flags false does not prove the role is on site
        if location.get("hybrid"):
            remote = RemoteType.HYBRID
        elif location.get("remote"):
            remote = RemoteType.FULLY_REMOTE
        permanent = (item.get("typeOfEmployment") or {}).get("id") == "permanent"
        return RawJob(
            external_id=str(item["id"]),
            title=item["name"],
            url=item.get("postingUrl") or item["applyUrl"],
            description_html=body,
            locations=[
                place
                for place in (
                    location.get("fullLocation") or location.get("city"),
                    str(location.get("country") or "").upper(),
                )
                if place
            ],
            remote_hint=remote,
            employment_hint=EmploymentType.PERMANENT if permanent else EmploymentType.UNKNOWN,
            published_at=from_iso(item.get("releasedDate")),
        )
