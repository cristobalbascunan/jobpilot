from app.collectors.base import Collector, CollectorError, RawJob, from_iso
from app.enums import EmploymentType, RemoteType

WORKPLACE = {"remote": RemoteType.FULLY_REMOTE, "hybrid": RemoteType.HYBRID, "onsite": RemoteType.ONSITE}
EMPLOYMENT = {
    "contract": EmploymentType.CONTRACTOR,
    "intern": EmploymentType.FIXED_TERM,
    "temporary": EmploymentType.FIXED_TERM,
}


class AshbyCollector(Collector):
    URL = "https://api.ashbyhq.com/posting-api/job-board/{}"

    async def fetch(self, identifier: str) -> list[RawJob]:
        data = await self.get_json(
            self.URL.format(self.check_identifier(identifier)), {"includeCompensation": "true"}
        )
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise CollectorError("unexpected Ashby response")
        return [self._parse(item) for item in data["jobs"] if item.get("isListed", True)]

    @staticmethod
    def _parse(item: dict) -> RawJob:
        locations = [item.get("location") or ""]
        locations += [other.get("location") or "" for other in item.get("secondaryLocations") or []]
        remote = WORKPLACE.get(str(item.get("workplaceType") or "").lower(), RemoteType.UNKNOWN)
        if remote is RemoteType.UNKNOWN and item.get("isRemote"):
            remote = RemoteType.FULLY_REMOTE

        salary: dict = {}
        for component in (item.get("compensation") or {}).get("summaryComponents") or []:
            if component.get("compensationType") == "Salary" and component.get("interval") == "1 YEAR":
                salary = component
                break

        return RawJob(
            external_id=item.get("id") or item["jobUrl"],
            title=item["title"],
            url=item["jobUrl"],
            description_html=item.get("descriptionHtml") or "",
            description_text="" if item.get("descriptionHtml") else item.get("descriptionPlain") or "",
            locations=[place for place in locations if place],
            remote_hint=remote,
            employment_hint=EMPLOYMENT.get(
                str(item.get("employmentType") or "").lower(), EmploymentType.UNKNOWN
            ),
            salary_min=salary.get("minValue"),
            salary_max=salary.get("maxValue"),
            currency=salary.get("currencyCode"),
            published_at=from_iso(item.get("publishedAt")),
        )
