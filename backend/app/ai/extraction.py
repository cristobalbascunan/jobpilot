"""Rule-based extraction from a posting. Nothing here guesses: what the text does not say is UNKNOWN."""

import re
from collections.abc import Iterable
from html.parser import HTMLParser

from pydantic import BaseModel

from app.catalog import get_catalog
from app.catalog.skills import find_skills
from app.collectors.base import RawJob
from app.enums import EmploymentType, RemoteType, SpainEligibility

VERSION = 6


class Extracted(BaseModel):
    description: str
    location: str
    remote_type: RemoteType
    employment_type: EmploymentType
    spain_eligibility: SpainEligibility
    salary_min: int | None = None
    salary_max: int | None = None
    currency: str | None = None
    skills: dict[str, bool] = {}
    experience_years: float | None = None
    languages_required: list[str] = []
    category_strength: dict[str, float] = {}


class _Text(HTMLParser):
    BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _Text()
    parser.feed(markup)
    parser.close()
    text = "".join(parser.parts).replace("\xa0", " ").replace("\x00", "")
    lines = (re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


# --- location ---------------------------------------------------------------

_SPAIN = _rx(
    r"\b(spain|españa|madrid|barcelona|valencia|sevilla|seville|m[aá]laga|bilbao|zaragoza|vizcaya|bizkaia|alicante|alacant|getafe|vigo|gij[oó]n|oviedo|santander|pamplona|"
    r"valladolid|salamanca|badajoz|murcia|granada|coru[nñ]a|las palmas|sant cugat)\b"
)
_BROAD = _rx(r"\b(europe|european union|eu|emea|worldwide|anywhere|global(?:ly)?)\b")
_ELSEWHERE = _rx(
    r"\b(united states|usa|u\.s\.|us|united kingdom|uk|germany|france|india|canada|brazil|brasil|colombia|"
    r"mexico|méxico|argentina|chile|peru|poland|netherlands|ireland|italy|portugal|australia|japan|"
    r"singapore|israel|china|latam|latin america|americas|north america|apac|romania|norway|sweden|denmark|"
    r"finland|switzerland|austria|belgium|czechia|turkey|philippines|south africa|new zealand|korea)\b"
)
_HYBRID_TEXT = _rx(
    r"hybrid (?:role|position|model|work|working|set-?up)|"
    r"(?:modelo|trabajo|posici[oó]n|formato|modalidad) h[ií]brid|"
    r"modalidad:? h[ií]brid|semi-?presencial|"
    r"\d\s*(?:-\s*\d\s*)?days? (?:a|per) week (?:in|at|from) (?:the|our) office|"
    r"d[ií]as? (?:a la semana |por semana )?(?:en|a) (?:la |nuestra )?oficina"
)
# Money figures that describe the business, not the pay.
_NOT_PAY = _rx(
    r"\b(arr|mrr|revenue|funding|raised|valuation|budget|portfolio|quota|turnover|facturaci[oó]n)\b"
)
_REMOTE_TEXT = _rx(
    r"fully[\s-]remote|100\s?% remote|remote[\s-]first|100\s?% (?:en )?(?:remoto|teletrabajo)|"
    r"totalmente (?:en )?remoto|"
    r"teletrabajo (?:total|completo|100)|full[\s-]remote|en remoto 100"
)
_US_ONLY = _rx(r"(?:must|need to) (?:be )?(?:based|located|reside) in the (?:united states|us\b|u\.s\.)")


def remote_type(raw: RawJob, description: str) -> RemoteType:
    if raw.remote_hint is not RemoteType.UNKNOWN:
        return raw.remote_hint
    header = " ".join([raw.title, *raw.locations])
    if _rx(r"\bhybrid|h[ií]brid|semi-?presencial").search(header) or _HYBRID_TEXT.search(description):
        return RemoteType.HYBRID
    if _rx(r"\bremot[eo]\b|\bhome[\s-]based\b|\bteletrabajo\b").search(header) or _REMOTE_TEXT.search(
        description
    ):
        return RemoteType.FULLY_REMOTE
    if _rx(r"\bon-?site\b|\bpresencial\b").search(header):
        return RemoteType.ONSITE
    return RemoteType.UNKNOWN


def spain_eligibility(raw: RawJob, description: str) -> SpainEligibility:
    places = " | ".join(raw.locations)
    header = f"{raw.title} | {places}"
    if _SPAIN.search(header) or "ES" in raw.locations:
        return SpainEligibility.CONFIRMED
    if _BROAD.search(header):
        return SpainEligibility.POSSIBLE
    if _ELSEWHERE.search(places):
        return SpainEligibility.NOT_ELIGIBLE
    if _rx(r"remote(?:ly)? (?:from|in|within|across) spain|remoto (?:desde|en) españa").search(description):
        return SpainEligibility.CONFIRMED
    if _US_ONLY.search(description):
        return SpainEligibility.NOT_ELIGIBLE
    if _rx(r"remote(?:ly)? (?:from |in |within |across )?(?:anywhere|europe|the eu\b|emea)").search(
        description
    ):
        return SpainEligibility.POSSIBLE
    return SpainEligibility.UNKNOWN


def employment_type(raw: RawJob, description: str) -> EmploymentType:
    if raw.employment_hint is not EmploymentType.UNKNOWN:
        return raw.employment_hint
    text = f"{raw.title}\n{description}"
    if _rx(
        r"permanent (?:contract|position|role|employment|job)|contrato indefinido|indefinite contract|"
        r"unbefristet"
    ).search(text):
        return EmploymentType.PERMANENT
    if _rx(r"fixed[\s-]term|temporary contract|contrato temporal|\binternship\b").search(text):
        return EmploymentType.FIXED_TERM
    if _rx(
        r"(?:this is an?|as an?) (?:freelance|contractor)|(?:contractor|freelance) (?:position|role|basis)|"
        r"b2b contract"
    ).search(text):
        return EmploymentType.CONTRACTOR
    return EmploymentType.UNKNOWN


# --- salary -----------------------------------------------------------------

_AMOUNT = r"(\d{1,3}(?:[.,]\d{3})|\d{2,3}(?:[.,]\d)?\s?k)"
_LOW = r"(\d{1,3}(?:[.,]\d{3})|\d{2,3}(?:[.,]\d)?(?:\s?k)?)"  # "40-50k" puts the k only once
_RANGE = _rx(
    rf"(€|\beur\b)?\s?{_LOW}\s?(€|\beur\b)?\s*(?:-|–|—|\bto\b|\band\b|\ba\b|\by\b)\s*"
    rf"(€|\beur\b)?\s?{_AMOUNT}\s?(€|\beur\b)?"
)


def _number(text: str) -> int:
    text = text.lower().replace(" ", "")
    if text.endswith("k"):
        return int(float(text[:-1].replace(",", ".")) * 1000)
    return int(text.replace(",", "").replace(".", ""))


def salary_from_text(description: str) -> tuple[int, int] | None:
    """An annual EUR range. Several different ranges with no Spanish one is ambiguous: return None."""
    ranges: list[tuple[tuple[int, int], bool]] = []
    for line in description.splitlines():
        if _NOT_PAY.search(line):
            continue
        for match in _RANGE.finditer(line):
            if not any(match.group(i) for i in (1, 3, 4, 6)):
                continue
            low, high = _number(match.group(2)), _number(match.group(5))
            if low < 1000 and match.group(5).lower().endswith("k"):
                low *= 1000  # "40-50k"
            if 15000 <= low <= high <= 400000:
                ranges.append(((low, high), bool(_SPAIN.search(line))))
    spanish = {value for value, in_spain in ranges if in_spain}
    candidates = spanish or {value for value, _ in ranges}
    return candidates.pop() if len(candidates) == 1 else None


# --- requirements -----------------------------------------------------------


def experience_years(description: str) -> float | None:
    years = [
        int(match.group(1))
        for line in description.splitlines()
        if _rx(r"experience|experiencia").search(line)
        for match in _rx(r"\b(\d{1,2})\s?\+?\s?(?:(?:-|–|to|a)\s?\d{1,2}\s?\+?\s?)?(?:years?|años)").finditer(
            line
        )
        if int(match.group(1)) <= 15
    ]
    return float(max(years)) if years else None


LANGUAGES = {
    "English": r"english|inglés|ingles",
    "Spanish": r"spanish|español|castellano",
    "German": r"german|alemán|deutsch",
    "French": r"french|francés|français",
    "Dutch": r"dutch|neerlandés",
    "Italian": r"italian[o]?",
    "Portuguese": r"portuguese|portugués",
    "Polish": r"polish",
    "Catalan": r"catal[aáà]n?",
    "Basque": r"basque|euskera",
    "Galician": r"galician|gallego",
}


def languages_required(description: str) -> list[str]:
    level = (
        r"(?:fluent|fluency|native|proficien\w+|business[\s-]level|b2|c1|c2|"
        r"nativ[oa]|avanzado|fluido|nivel alto)"
    )
    found = []
    for name, rx in LANGUAGES.items():
        pattern = (
            rf"{level}[^.\n]{{0,25}}\b(?:{rx})\b|"
            rf"\b(?:{rx})\b[^.\n]{{0,25}}(?:required|mandatory|is a must|imprescindible|{level})"
        )
        matches = [line for line in description.splitlines() if _rx(pattern).search(line)]
        if any(not _rx(r"\bplus\b|nice[\s-]to[\s-]have|bonus|valorable").search(line) for line in matches):
            found.append(name)
    return found


def extract(raw: RawJob, own_skills: Iterable[str] = ()) -> Extracted:
    description = "\n".join(
        part for part in (raw.description_text.strip(), html_to_text(raw.description_html)) if part
    ).replace("\x00", "")
    skills = find_skills(raw.title, description, own_skills)

    if raw.salary_min or raw.salary_max:
        low, high, currency = raw.salary_min, raw.salary_max, (raw.currency or "").upper() or None
    else:
        low, high = salary_from_text(description) or (None, None)
        currency = "EUR" if low else None

    return Extracted(
        description=description,
        location="; ".join(dict.fromkeys(raw.locations)),
        remote_type=remote_type(raw, description),
        employment_type=employment_type(raw, description),
        spain_eligibility=spain_eligibility(raw, description),
        salary_min=int(low) if low else None,
        salary_max=int(high) if high else None,
        currency=currency,
        skills=skills,
        experience_years=experience_years(description),
        languages_required=languages_required(description),
        category_strength=get_catalog().strengths(raw.title, skills),
    )
