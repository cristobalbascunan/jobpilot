"""Teamtailor (RSS), Personio (XML) and Workable (JSON widget)."""

import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from app.collectors.base import Collector, CollectorError, RawJob, from_iso
from app.enums import EmploymentType, RemoteType

TT = "{https://teamtailor.com/locations}"
_SAYS_REMOTE = re.compile(r"100\s?%\s?(?:remoto|remote|teletrabajo)|full[\s-]?remote", re.IGNORECASE)


def parse_xml(text: str) -> ET.Element:
    if "<!DOCTYPE" in text[:2000] or "<!ENTITY" in text:
        raise CollectorError("refusing XML with a DTD")
    try:
        return ET.fromstring(text.encode())
    except ET.ParseError as error:
        raise CollectorError(f"invalid XML: {error}") from None


class TeamtailorCollector(Collector):
    PAGE = 100

    async def fetch(self, identifier: str) -> list[RawJob]:
        url = f"https://{self.check_identifier(identifier)}.teamtailor.com/jobs.rss"
        jobs: dict[str, RawJob] = {}
        for offset in range(0, 1000, self.PAGE):
            root = parse_xml(await self.get_text(url, {"per_page": self.PAGE, "offset": offset}))
            if root.tag != "rss":
                raise CollectorError("unexpected Teamtailor response")
            items = root.findall("./channel/item")
            before = len(jobs)
            for item in items:
                job = self._parse(item)
                jobs[job.external_id] = job
            if len(items) < self.PAGE or len(jobs) == before:
                break
        return list(jobs.values())

    @staticmethod
    def _parse(item: ET.Element) -> RawJob:
        title = item.findtext("title") or ""
        places = []
        for location in item.iter(f"{TT}location"):
            places.append(
                ", ".join(filter(None, (location.findtext(f"{TT}city"), location.findtext(f"{TT}country"))))
            )
        status = (item.findtext("remoteStatus") or "").lower()
        remote = {"fully": RemoteType.FULLY_REMOTE, "hybrid": RemoteType.HYBRID}.get(
            status, RemoteType.UNKNOWN
        )
        if _SAYS_REMOTE.search(title):  # the title is written by hand and beats a default dropdown
            remote = RemoteType.FULLY_REMOTE
        date = item.findtext("pubDate")
        return RawJob(
            external_id=item.findtext("guid") or item.findtext("link"),
            title=title,
            url=item.findtext("link"),
            description_html=item.findtext("description") or "",
            locations=[place for place in places if place],
            remote_hint=remote,
            published_at=parsedate_to_datetime(date) if date else None,
        )


class PersonioCollector(Collector):
    async def fetch(self, identifier: str) -> list[RawJob]:
        host = f"https://{self.check_identifier(identifier)}.jobs.personio.de"
        root = parse_xml(await self.get_text(f"{host}/xml"))
        if root.tag != "workzag-jobs":
            raise CollectorError("unexpected Personio response")
        return [self._parse(position, host) for position in root.findall("position")]

    @staticmethod
    def _parse(position: ET.Element, host: str) -> RawJob:
        number = position.findtext("id")
        body = (
            "".join(
                f"<h3>{part.findtext('name') or ''}</h3>{part.findtext('value') or ''}"
                for part in position.iter("jobDescription")
            )
            or position.findtext("jobDescriptionCombined")
            or ""
        )
        offices = [position.findtext("office")] + [
            o.text for o in position.findall("additionalOffices/office")
        ]
        kind = (position.findtext("employmentType") or "").lower()
        return RawJob(
            external_id=number,
            title=position.findtext("name") or "",
            url=f"{host}/job/{number}",
            description_html=body,
            locations=[office for office in offices if office],
            employment_hint={
                "permanent": EmploymentType.PERMANENT,
                "intern": EmploymentType.FIXED_TERM,
                "trainee": EmploymentType.FIXED_TERM,
                "freelance": EmploymentType.CONTRACTOR,
            }.get(kind, EmploymentType.UNKNOWN),
            published_at=from_iso(position.findtext("createdAt")),
        )


class WorkableCollector(Collector):
    URL = "https://apply.workable.com/api/v1/widget/accounts/{}"

    async def fetch(self, identifier: str) -> list[RawJob]:
        data = await self.get_json(self.URL.format(self.check_identifier(identifier)), {"details": "true"})
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise CollectorError("unexpected Workable response")
        return [self._parse(item) for item in data["jobs"]]

    @staticmethod
    def _parse(item: dict) -> RawJob:
        places = [
            ", ".join(filter(None, (place.get("city"), place.get("country"))))
            for place in item.get("locations") or []
        ]
        remote = str(item.get("telecommuting")).lower() == "true"
        published = item.get("published_on")
        return RawJob(
            external_id=item["shortcode"],
            title=item["title"],
            url=item["url"],
            description_html=item.get("description") or "",
            locations=[place for place in places if place],
            remote_hint=RemoteType.FULLY_REMOTE if remote else RemoteType.UNKNOWN,
            published_at=from_iso(published),
        )
