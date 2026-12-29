"""Find the skills an ad asks for, and whether it calls them required or nice to have."""

import re
from collections.abc import Iterable

from app.catalog import get_catalog, plain

_PREFERRED_HEADING = re.compile(
    r"nice[\s-]to[\s-]have|bonus|preferred|pluses|extra points|valorable|deseable|se valorar"
)
_OTHER_HEADING = re.compile(
    r"requirement|qualification|must[\s-]have|you have|you bring|responsibilit|"
    r"what you|benefit|we offer|requisitos|ofrecemos|funciones|about"
)
_INLINE_PREFERRED = re.compile(
    r"\b(?:is|are|would be) (?:a )?(?:big |strong )?(?:plus|bonus)|nice[\s-]to[\s-]have|se valorar"
)


def find_skills(title: str, description: str, own_skills: Iterable[str] = ()) -> dict[str, bool]:
    """Return {skill: required}. A skill that appears as required anywhere stays required."""
    text = plain(f"{title}\n{description}")
    patterns = get_catalog().skills_in(text, own_skills)
    found: dict[str, bool] = {}
    preferred_section = False
    for line in text.splitlines():
        heading = len(line) < 70
        if heading and _PREFERRED_HEADING.search(line):
            preferred_section = True
        elif heading and _OTHER_HEADING.search(line):
            preferred_section = False
        required = not (preferred_section or _INLINE_PREFERRED.search(line))
        for name, pattern in patterns.items():
            if pattern.search(line):
                found[name] = found.get(name, False) or required
    return found
