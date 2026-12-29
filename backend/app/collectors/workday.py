import re

from app.collectors.base import Collector, CollectorError, RawJob, from_iso
from app.enums import RemoteType

SPAIN = "bd34c524a6a04ae6915f5d96fa086199"  # Workday uses the same country id for every customer


class WorkdayCollector(Collector):
    """Spanish postings only. "accenture.wd103/AccentureCareers" is tenant.server/site."""

    pattern = re.compile(r"^[a-z0-9-]+\.wd\d+/[A-Za-z0-9_-]{1,80}$")
    PAGE = 20
    MAX = 1000

    async def fetch(self, identifier: str) -> list[RawJob]:
        host, site = self.validate(identifier).split("/")
        base = f"https://{host}.myworkdayjobs.com/wday/cxs/{host.split('.')[0]}/{site}"
        facet = self._country_facet(await self._page(base, {}, 0))
        listed: dict[str, dict] = {}
        for offset in range(0, self.MAX, self.PAGE):
            page = await self._page(base, {facet: [SPAIN]} if facet else {}, offset)
            for item in page:
                if item.get("externalPath"):
                    listed[item["externalPath"]] = item
            if len(page) < self.PAGE:
                break
        paths = [path for path, item in listed.items() if self.scope.wanted(item.get("title") or "")]
        details = await self.details([base + path for path in paths])
        jobs = [self._parse(detail["jobPostingInfo"]) for detail in details]
        return [job for job in jobs if "Spain" in job.locations]

    async def _page(self, base: str, facets: dict, offset: int):
        body = {"appliedFacets": facets, "limit": self.PAGE, "offset": offset, "searchText": ""}
        data = await self.post_json(f"{base}/jobs", body)
        if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list):
            raise CollectorError("unexpected Workday response")
        return (
            data["jobPostings"] if offset or facets else _First(data["jobPostings"], data.get("facets") or [])
        )

    @staticmethod
    def _country_facet(first) -> str | None:
        def search(facets):
            for facet in facets:
                values = facet.get("values") or []
                if any(value.get("id") == SPAIN for value in values):
                    return facet.get("facetParameter")
                if found := search(values):
                    return found
            return None

        return search(first.facets)

    @staticmethod
    def _parse(info: dict) -> RawJob:
        mode = (info.get("remoteType") or "").lower()
        remote = RemoteType.UNKNOWN
        if "hybrid" in mode or "híbrid" in mode:
            remote = RemoteType.HYBRID
        elif "remot" in mode:
            remote = RemoteType.FULLY_REMOTE
        elif "site" in mode or "presencial" in mode:
            remote = RemoteType.ONSITE
        places = [info.get("location"), *(info.get("additionalLocations") or [])]
        country = (info.get("country") or {}).get("descriptor")
        return RawJob(
            external_id=info.get("jobReqId") or info["id"],
            title=info["title"],
            url=info["externalUrl"],
            description_html=info.get("jobDescription") or "",
            locations=[place for place in (*places, country) if place],
            remote_hint=remote,
            published_at=from_iso(info.get("startDate")),
        )


class _First(list):
    def __init__(self, postings, facets):
        super().__init__(postings)
        self.facets = facets
