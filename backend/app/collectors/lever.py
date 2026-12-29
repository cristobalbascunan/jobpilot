import re

from app.collectors.base import Collector, CollectorError, RawJob, from_millis
from app.enums import EmploymentType, RemoteType

WORKPLACE = {
    "remote": RemoteType.FULLY_REMOTE,
    "hybrid": RemoteType.HYBRID,
    "onsite": RemoteType.ONSITE,
    "on-site": RemoteType.ONSITE,
}


def employment_from_commitment(commitment: str) -> EmploymentType:
    text = commitment.lower()
    if any(word in text for word in ("contractor", "freelance", "contract")):
        return EmploymentType.CONTRACTOR
    if any(word in text for word in ("intern", "temporary", "fixed", "temporal")):
        return EmploymentType.FIXED_TERM
    if any(word in text for word in ("permanent", "indefinido")):
        return EmploymentType.PERMANENT
    return EmploymentType.UNKNOWN  # "Full-time" says nothing about permanence


class LeverCollector(Collector):
    """Identifiers on Lever's EU instance are written as "eu:site"."""

    pattern = re.compile(r"^(eu:)?[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")

    async def fetch(self, identifier: str) -> list[RawJob]:
        host, site = "api.lever.co", identifier
        if identifier.startswith("eu:"):
            host, site = "api.eu.lever.co", identifier[3:]
        data = await self.get_json(
            f"https://{host}/v0/postings/{self.check_identifier(site)}", {"mode": "json"}
        )
        if not isinstance(data, list):
            raise CollectorError("unexpected Lever response")
        return [self._parse(item) for item in data]

    @staticmethod
    def _parse(item: dict) -> RawJob:
        categories = item.get("categories") or {}
        parts = [item.get("descriptionPlain") or ""]
        lists_html = "".join(
            f"<h3>{block.get('text', '')}</h3><ul>{block.get('content', '')}</ul>"
            for block in item.get("lists") or []
        )
        locations = list(categories.get("allLocations") or [categories.get("location") or ""])
        if item.get("country"):
            locations.append(item["country"])
        salary = item.get("salaryRange") or {}
        yearly = str(salary.get("interval", "")).startswith("per-year")
        return RawJob(
            external_id=item["id"],
            title=item["text"],
            url=item["hostedUrl"],
            description_text="\n".join(parts + [item.get("additionalPlain") or ""]),
            description_html=lists_html,
            locations=[place for place in locations if place],
            remote_hint=WORKPLACE.get(str(item.get("workplaceType", "")).lower(), RemoteType.UNKNOWN),
            employment_hint=employment_from_commitment(categories.get("commitment") or ""),
            salary_min=salary.get("min") if yearly else None,
            salary_max=salary.get("max") if yearly else None,
            currency=salary.get("currency") if yearly else None,
            published_at=from_millis(item.get("createdAt")),
        )
