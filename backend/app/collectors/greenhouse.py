import html

from app.collectors.base import Collector, CollectorError, RawJob, from_iso


class GreenhouseCollector(Collector):
    URL = "https://boards-api.greenhouse.io/v1/boards/{}/jobs"

    async def fetch(self, identifier: str) -> list[RawJob]:
        data = await self.get_json(self.URL.format(self.check_identifier(identifier)), {"content": "true"})
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise CollectorError("unexpected Greenhouse response")
        return [self._parse(item) for item in data["jobs"]]

    @staticmethod
    def _parse(item: dict) -> RawJob:
        locations = [(item.get("location") or {}).get("name") or ""]
        locations += [
            office.get("location") or office.get("name") or "" for office in item.get("offices") or []
        ]
        return RawJob(
            external_id=str(item["id"]),
            title=item["title"],
            url=item["absolute_url"],
            # Greenhouse sends the HTML entity-escaped.
            description_html=html.unescape(item.get("content") or ""),
            locations=[place for place in locations if place],
            published_at=from_iso(item.get("first_published") or item.get("updated_at")),
        )
