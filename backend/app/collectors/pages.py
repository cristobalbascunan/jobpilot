"""Company career sites without an API: read the listing, then each posting that could fit."""

import html
import re
from datetime import UTC, datetime
from urllib.parse import unquote, urljoin

from app.ai.extraction import html_to_text
from app.collectors.base import Collector, CollectorError, RawJob
from app.enums import RemoteType


def links(page: str, base: str, pattern: str) -> list[str]:
    found = (urljoin(base, html.unescape(href)).split("#")[0] for href in re.findall(r'href="([^"]+)"', page))
    return list(dict.fromkeys(url for url in found if re.search(pattern, url)))


def text_of(markup: str) -> str:
    return " ".join(html_to_text(markup).split())


def heading(page: str) -> str:
    match = re.search(r"<h1[^>]*>([\s\S]*?)</h1>", page)
    return text_of(match.group(1)) if match else ""


class SuccessFactorsCollector(Collector):
    """SAP career sites (Minsait/Indra, GFT). The identifier is the site's host name."""

    pattern = re.compile(r"^(?=.{4,100}$)[a-z0-9-]+(\.[a-z0-9-]+)+$")
    PAGE = 25
    MAX_PAGES = 4

    async def fetch(self, identifier: str) -> list[RawJob]:
        base = f"https://{self.validate(identifier)}/"
        urls: dict[str, str] = {}
        for query in self.scope.searches:
            for page_number in range(self.scope.pages(self.MAX_PAGES, 24)):
                page = await self.get_text(
                    f"{base}search/",
                    {"q": query, "locationsearch": "ES", "startrow": page_number * self.PAGE},
                )
                if "/search" not in page:
                    raise CollectorError("unexpected SuccessFactors page")
                found = links(page, base, r"/job/.+/\d+/?$")
                before = len(urls)
                urls |= {url.rstrip("/").rsplit("/", 1)[1]: url for url in found}
                if len(found) < self.PAGE or len(urls) == before:
                    break
        # The address is ".../job/<title>/<number>".
        relevant = {
            key: url for key, url in urls.items() if self.scope.wanted(unquote(url).split("/job/")[1])
        }
        pages = await self.details(list(relevant.values()), as_text=True, keep_missing=True)
        jobs = [
            self._parse(key, url, page)
            for (key, url), page in zip(relevant.items(), pages, strict=True)
            if page
        ]
        return [job for job in jobs if job and "ES" in job.locations]

    @staticmethod
    def _parse(key: str, url: str, page: str) -> RawJob | None:
        def meta(name: str) -> list[str]:
            return [html.unescape(v) for v in re.findall(rf'itemprop="{name}" content="([^"]*)"', page)]

        body = re.search(
            r'itemprop="description"[^>]*>([\s\S]*?)<div class="(?:applylink|job-?footer|btn)', page
        )
        start = page.find('itemprop="description"')
        title = heading(page)
        if start < 0 or not title:
            return None  # the posting closed between the listing and this request
        markup = body.group(1) if body else page[page.index(">", start) + 1 :].split("<footer")[0]
        date = (meta("datePosted") or [""])[0]
        try:
            published = datetime.strptime(date, "%a %b %d %H:%M:%S UTC %Y").replace(tzinfo=UTC)
        except ValueError:
            published = None
        return RawJob(
            external_id=key,
            title=title,
            url=url,
            description_html=markup,
            published_at=published,
            locations=list(dict.fromkeys(meta("addressLocality") + meta("addressCountry"))),
        )


SITES = {
    "hiberus": ("https://www.hiberus.com/unete/ofertas-de-empleo", r"/unete/ofertas-de-empleo/[^/?]+$"),
    "izertis": ("https://jobs.izertis.com/jobs", r"//jobs\.izertis\.com/jobs/[^/?]+$"),
    "capitole": (
        "https://careers.capitole-consulting.com/",
        r"careers\.capitole-consulting\.com/[^/]+-[\w-]{12}/$",
    ),
}


class CareersPageCollector(Collector):
    """Sites whose layout was checked by hand. The identifier is a key of SITES."""

    MAX_PAGES = 30

    async def fetch(self, identifier: str) -> list[RawJob]:
        if identifier not in SITES:
            raise CollectorError(f"unknown careers page: {identifier}")
        start, pattern = SITES[identifier]
        urls: dict[str, None] = {}
        for number in range(1, self.MAX_PAGES + 1):
            page = await self.get_text(start, {"page": number} if number > 1 else None)
            before = len(urls)
            urls |= dict.fromkeys(links(page, start, pattern))
            if len(urls) == before or f"page={number + 1}" not in page:
                break
        if not urls:
            raise CollectorError("no postings found; the page layout probably changed")
        relevant = [url for url in urls if self.scope.wanted(unquote(url).rstrip("/").rsplit("/", 1)[1])]
        pages = await self.details(relevant, as_text=True, keep_missing=True)
        parse = getattr(self, f"_{identifier}")
        jobs = [parse(url, page) for url, page in zip(relevant, pages, strict=True) if page and heading(page)]
        if relevant and not jobs:
            raise CollectorError("no posting could be read; the page layout probably changed")
        return jobs

    @staticmethod
    def _job(url: str, page: str, body: str, place: str = "", remote=RemoteType.UNKNOWN) -> RawJob:
        return RawJob(
            external_id=url.rstrip("/").rsplit("/", 1)[1],
            title=heading(page),
            url=url,
            description_html=body,
            locations=[place] if place else [],
            remote_hint=remote,
        )

    @classmethod
    def _hiberus(cls, url: str, page: str) -> RawJob:
        fields = {
            text_of(k).lower(): text_of(v)
            for k, v in re.findall(r"<dt[^>]*>([\s\S]*?)</dt>\s*<dd[^>]*>([\s\S]*?)</dd>", page)
        }
        mode = next((v.lower() for k, v in fields.items() if k.startswith("modalidad")), "")
        remote = RemoteType.UNKNOWN
        if "híbrid" in mode or "flexible" in mode:  # "Presencial flexible"
            remote = RemoteType.HYBRID
        elif "remot" in mode or "teletrabajo" in mode:
            remote = RemoteType.FULLY_REMOTE
        elif "presencial" in mode:
            remote = RemoteType.ONSITE
        body = page[page.find("Acerca del empleo") :].split("<footer")[0]
        return cls._job(url, page, body, fields.get("ubicación", ""), remote)

    @classmethod
    def _izertis(cls, url: str, page: str) -> RawJob:
        body = page[page.find("general-content") :].split("<footer")[0]
        place = re.search(r"huge-(?:location|maps)[^>]*>\s*</i>\s*(?:<[^>]+>\s*)*([^<]+)", page)
        return cls._job(url, page, body[body.find(">") + 1 :], text_of(place.group(1)) if place else "")

    @classmethod
    def _capitole(cls, url: str, page: str) -> RawJob:
        text = text_of(page)
        place = re.search(r"Localización (.{2,120}?) (?:Experiencia|Inscribirme|Salario|Departamento)", text)
        body = page[page.rfind("<h1") :]
        body = body[max(body.find("Descripción"), 0) :].split("<footer")[0]
        return cls._job(url, page, body, place.group(1) if place else "")
