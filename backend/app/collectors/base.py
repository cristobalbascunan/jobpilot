import asyncio
import re
from abc import ABC, abstractmethod
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel

from app.catalog import Scope, get_catalog
from app.enums import EmploymentType, RemoteType

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
RETRY_STATUS = {429, 500, 502, 503, 504}


class CollectorError(Exception):
    pass


class Gone(CollectorError):
    """The page no longer exists."""


class RawJob(BaseModel):
    """What every source returns, whatever its original format."""

    external_id: str
    title: str
    url: str
    company: str | None = None  # only for boards that carry many companies
    description_html: str = ""
    description_text: str = ""
    locations: list[str] = []
    remote_hint: RemoteType = RemoteType.UNKNOWN
    employment_hint: EmploymentType = EmploymentType.UNKNOWN
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str | None = None
    published_at: datetime | None = None


class Collector(ABC):
    # False when the source only shows a window of results, so a missing job is not a closed one.
    complete = True
    pattern = _IDENTIFIER

    def __init__(
        self,
        client: httpx.AsyncClient,
        retries: int = 3,
        backoff: float = 1.0,
        scope: Scope | None = None,
    ):
        self.client = client
        self.scope = scope or get_catalog().scope(get_catalog().roles)
        self.retries = retries
        self.backoff = backoff

    @abstractmethod
    async def fetch(self, identifier: str) -> list[RawJob]:
        """Return every published posting. Raise CollectorError rather than return a partial list."""

    @staticmethod
    def check_identifier(identifier: str) -> str:
        # The identifier goes into a URL path, so it must not be able to change the request.
        if not _IDENTIFIER.match(identifier):
            raise CollectorError(f"invalid board identifier: {identifier!r}")
        return identifier

    @classmethod
    def validate(cls, identifier: str) -> str:
        if not cls.pattern.match(identifier):
            raise CollectorError(f"invalid identifier: {identifier!r}")
        return identifier

    async def get_json(self, url: str, params: dict | None = None, **options):
        return await self._send("GET", url, lambda response: response.json(), params=params, **options)

    async def post_json(self, url: str, body: dict):
        return await self._send("POST", url, lambda response: response.json(), json=body)

    async def details(self, urls: list[str], *, as_text=False, keep_missing=False, **options) -> list:
        """Fetch many postings, three at a time. One that closed meanwhile (404/410) is skipped or None."""
        gate = asyncio.Semaphore(3)

        async def one(url: str):
            async with gate:
                try:
                    read = (lambda r: r.text) if as_text else (lambda r: r.json())
                    return await self._send("GET", url, read, **options)
                except Gone:
                    return None
                finally:
                    await asyncio.sleep(0.1 if self.backoff else 0)

        results = await asyncio.gather(*(one(url) for url in urls))
        return results if keep_missing else [result for result in results if result is not None]

    async def get_text(self, url: str, params: dict | None = None) -> str:
        return await self._send("GET", url, lambda response: response.text, params=params)

    async def _send(self, method: str, url: str, read, **options):
        last = ""
        for attempt in range(self.retries):
            try:
                response = await self.client.request(method, url, follow_redirects=True, **options)
                if response.status_code == 200:
                    return read(response)
                last = f"HTTP {response.status_code}"
                if response.status_code in (404, 410):
                    raise Gone(f"{method} {url} failed: {last}")
                if response.status_code not in RETRY_STATUS:
                    break
            except (httpx.HTTPError, ValueError) as error:
                last = f"{type(error).__name__}: {error}"
            if attempt < self.retries - 1:
                await asyncio.sleep(self.backoff * 2**attempt)
        raise CollectorError(f"{method} {url} failed: {last}")


def from_millis(value) -> datetime | None:
    return datetime.fromtimestamp(value / 1000, UTC) if value else None


def from_iso(value) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
