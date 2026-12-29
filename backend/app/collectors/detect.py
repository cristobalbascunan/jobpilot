"""Find which hiring system is behind a careers page address."""

import re

import httpx

from app.enums import SourceType

_NAME = r"([A-Za-z0-9][A-Za-z0-9._-]*)"
PATTERNS = [
    (
        SourceType.GREENHOUSE,
        rf"(?:job-)?boards(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?{_NAME}",
        "{}",
    ),
    (SourceType.LEVER, rf"jobs\.eu\.lever\.co/{_NAME}", "eu:{}"),
    (SourceType.LEVER, rf"jobs\.lever\.co/{_NAME}", "{}"),
    (SourceType.ASHBY, rf"jobs\.ashbyhq\.com/{_NAME}", "{}"),
    (SourceType.SMARTRECRUITERS, rf"(?:jobs|careers)\.smartrecruiters\.com/{_NAME}", "{}"),
    (SourceType.TEAMTAILOR, r"//([a-z0-9-]+)\.teamtailor\.com", "{}"),
    (SourceType.PERSONIO, r"//([a-z0-9-]+)\.jobs\.personio\.(?:de|com|es)", "{}"),
    (SourceType.WORKABLE, rf"apply\.workable\.com/(?!api/|j/){_NAME}", "{}"),
    (
        SourceType.WORKDAY,
        r"//([a-z0-9-]+\.wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}(?:-[A-Z]{2})?/)?([A-Za-z0-9_-]+)",
        "{}/{}",
    ),
]


def match(text: str) -> tuple[SourceType, str] | None:
    for source_type, pattern, template in PATTERNS:
        for found in re.finditer(pattern, text):
            if found.group(1) not in ("www", "app", "career", "careers", "assets", "embed"):
                return source_type, template.format(*found.groups())
    return None


async def detect(url: str, client: httpx.AsyncClient) -> tuple[SourceType, str] | None:
    if known := match(url):
        return known
    response = await client.get(url, follow_redirects=True)
    response.raise_for_status()
    if known := match(f"{response.url} {response.text}"):
        return known
    if "/talentcommunity/" in response.text and "/search/" in response.text:
        return SourceType.SUCCESSFACTORS, response.url.host
    return None
