"""Roles and skills, read from the TOML files in this folder and from the user's own `roles` folder.

Nothing here knows about a particular profession: adding one means adding a file, not code.
"""

import hashlib
import json
import logging
import re
import tomllib
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings

log = logging.getLogger(__name__)
FOLDER = Path(__file__).resolve().parent
NEVER = re.compile(r"(?!)")
NAMED, RELATED = 1.0, 0.6  # how sure we are that a posting is for a role


class CatalogError(ValueError):
    """A role file that cannot be used, with a message for the person who wrote it."""


def plain(text: str) -> str:
    """Lower case, without accents, and "desarrollador/a" or "ingeniero(a)" as one word."""
    text = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", text)).lower().replace("_", " ")
    return re.sub(r"(?<=\w)(?:/|\()(?:a|o|as|os)\b\)?", "", text)


def _phrase(phrase: str, not_after: str = r"\w") -> str:
    """ "data engineer*" -> regex. Spaces also match "-" or nothing, "*" any letters, "..." anything."""
    parts = []
    for piece in plain(phrase).split("..."):
        words = [re.escape(word).replace(r"\*", r"\w*") for word in piece.split()]
        if words:
            if "*" not in piece.split()[0]:
                # Same as starting with (?<!\w), but patterns that start with a word are much faster.
                words[0] += f"(?<![{not_after}]{words[0]})"
            elif not words[0].startswith(r"\w*"):
                words[0] = f"(?<![{not_after}])" + words[0]
            parts.append(r"[\s\-_/]*".join(words) + r"(?!\w)")
    if not parts:
        raise CatalogError("a phrase is empty")
    return ".*".join(parts)


def phrases(items: Iterable[str]) -> re.Pattern:
    items = list(items)
    return re.compile("|".join(_phrase(item) for item in items)) if items else NEVER


@lru_cache(maxsize=2000)
def _skill_pattern(aliases: tuple[str, ...]) -> re.Pattern:
    # Not after a dot either: "example.sql" is a file, not a skill.
    return re.compile("|".join(_phrase(alias, r"\w.") for alias in aliases))


def _mentions(aliases: tuple[str, ...], text: str) -> bool:
    """A cheap test before the pattern: are all the words of one alias somewhere in the text?"""
    return any(all(word in text for word in alias.split()) for alias in aliases)


@dataclass(frozen=True)
class Family:
    key: str
    name: str
    titles: re.Pattern
    skills: frozenset[str]


@dataclass(frozen=True)
class Role:
    key: str
    name: str
    family: str
    titles: re.Pattern
    searches: tuple[str, ...]
    skills: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    exclude: re.Pattern = NEVER
    stack: frozenset[str] = frozenset()
    related: re.Pattern = NEVER
    related_not: re.Pattern = NEVER
    related_needs: tuple[str, ...] = ()
    experimental: bool = False
    custom: bool = False


@dataclass(frozen=True)
class Scope:
    """What the collectors should look for. They never see the rest of the profile."""

    searches: tuple[str, ...]
    wanted: Callable[[str], bool]
    remote_only: bool = True

    def pages(self, most: int, total: int) -> int:
        """Pages to read per search, so that many roles do not mean endless requests."""
        return max(1, min(most, total // max(1, len(self.searches))))


@dataclass
class Catalog:
    families: dict[str, Family]
    stacks: dict[str, re.Pattern]
    roles: dict[str, Role]
    aliases: dict[str, tuple[str, ...]]
    plain_aliases: dict[str, tuple[str, ...]]
    groups: dict[str, str]
    signature: str
    problems: list[str] = field(default_factory=list)

    def strengths(self, title: str, skills: Iterable[str]) -> dict[str, float]:
        """How well a posting fits each role. Roles it does not fit are left out."""
        title, skills = plain(title), set(skills)
        stacks = {name for name, pattern in self.stacks.items() if pattern.search(title)}
        found = {}
        for role in self.roles.values():
            if role.exclude.search(title) or (role.stack and stacks and not stacks & role.stack):
                continue
            if role.titles.search(title) and (not role.needs or skills & set(role.needs)):
                found[role.key] = NAMED
            elif (
                role.related.search(title)
                and not role.related_not.search(title)
                and skills >= set(role.related_needs)
            ):
                found[role.key] = RELATED
        return found

    def canonical_skill(self, name: str) -> str | None:
        text = plain(name).strip()
        for canonical, aliases in self.aliases.items():
            if plain(canonical) == text or _skill_pattern(aliases).fullmatch(text):
                return canonical
        return None

    def skills_in(self, text: str, extra: Iterable[str] = ()) -> dict[str, re.Pattern]:
        """The skills named in a text that already went through `plain`, with the pattern that finds each."""
        ways = self.plain_aliases | {name: (plain(name),) for name in extra if plain(name).strip()}
        return {
            name: pattern
            for name, aliases in ways.items()
            if _mentions(aliases, text) and (pattern := _skill_pattern(aliases)).search(text)
        }

    def counts_for(self, skill: str, role_key: str) -> bool:
        """Excel in an ad for a programmer is noise; for an accountant it is a requirement."""
        role, group = self.roles.get(role_key), self.groups.get(skill)
        if role is None or group is None or skill in role.skills or role.family not in self.families:
            return True
        return group in self.families[role.family].skills

    def scope(self, role_keys: Iterable[str], remote_only: bool = True) -> Scope:
        roles = [self.roles[key] for key in role_keys if key in self.roles]
        families = {role.family for role in roles} & set(self.families)
        patterns = [self.families[key].titles for key in sorted(families)] + [role.titles for role in roles]

        def wanted(title: str) -> bool:
            text = plain(title)
            return any(pattern.search(text) for pattern in patterns)

        searches = tuple(dict.fromkeys(search for role in roles for search in role.searches))
        return Scope(searches, wanted, remote_only)


def _strings(data: dict, key: str, required: bool = False) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise CatalogError(f"'{key}' must be a list of words")
    if required and not value:
        raise CatalogError(f"'{key}' cannot be empty")
    return value


ROLE_FIELDS = {
    "name", "family", "titles", "needs", "stack", "exclude", "exclude_sets", "searches", "skills",
    "related", "experimental",
}  # fmt: skip


def parse_role(key: str, data: dict, shared: dict, skills: Iterable[str], custom: bool = False) -> Role:
    if unknown := set(data) - ROLE_FIELDS:
        raise CatalogError(f"unknown field: {', '.join(sorted(unknown))}")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,31}", key):
        raise CatalogError("the file name must be 2 to 32 letters, numbers or underscores")
    name, family, related = data.get("name"), data.get("family", ""), data.get("related", {})
    if not isinstance(name, str) or not name.strip():
        raise CatalogError("'name' is missing")
    if family not in shared["families"] and not (custom and not family):
        raise CatalogError(f"unknown family '{family}'")
    if missing := set(_strings(data, "stack")) - set(shared["stacks"]):
        raise CatalogError(f"unknown stack: {', '.join(sorted(missing))}")
    if missing := set(_strings(data, "exclude_sets")) - set(shared["exclude_sets"]):
        raise CatalogError(f"unknown exclude_sets: {', '.join(sorted(missing))}")
    named = [*_strings(data, "needs"), *_strings(related, "needs_all")]
    named += [] if custom else _strings(data, "skills")
    if missing := set(named) - set(skills):
        raise CatalogError(f"not in skills.toml: {', '.join(sorted(missing))}")
    exclude = [*_strings(data, "exclude")]
    for group in _strings(data, "exclude_sets"):
        exclude += shared["exclude_sets"][group]
    return Role(
        key=key,
        name=name.strip()[:120],
        family=family,
        titles=phrases(_strings(data, "titles", required=True)),
        searches=tuple(_strings(data, "searches", required=True)),
        skills=tuple(_strings(data, "skills")),
        needs=tuple(_strings(data, "needs")),
        exclude=phrases(exclude),
        stack=frozenset(_strings(data, "stack")),
        related=phrases(_strings(related, "titles")),
        related_not=phrases(_strings(related, "not_titles")),
        related_needs=tuple(_strings(related, "needs_all")),
        experimental=bool(data.get("experimental", False)),
        custom=custom,
    )


def _read(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def custom_folder() -> Path | None:
    folder = get_settings().data_dir
    return Path(folder) / "roles" if folder else None


@lru_cache
def get_catalog() -> Catalog:
    """Broken files of ours fail loudly; a broken file of the user is skipped and reported."""
    shared = _read(FOLDER / "shared.toml")
    grouped = _read(FOLDER / "skills.toml")
    aliases = {name: tuple(ways) for group in grouped.values() for name, ways in group.items()}
    groups = {name: group for group, names in grouped.items() for name in names}
    files = sorted((FOLDER / "roles").glob("*.toml"))
    roles = {path.stem.upper(): parse_role(path.stem.upper(), _read(path), shared, aliases) for path in files}

    problems, own = [], custom_folder()
    own_files = sorted(own.glob("*.toml")) if own and own.is_dir() else []
    for path in own_files:
        try:
            key = path.stem.upper()
            if key in roles:
                raise CatalogError("a role with this file name already exists")
            roles[key] = parse_role(key, _read(path), shared, aliases, custom=True)
        except (CatalogError, tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as error:
            problems.append(f"{path.name}: {error}")
            log.warning("role file skipped: %s: %s", path.name, error)

    digest = hashlib.sha256()
    for path in [Path(__file__), FOLDER / "shared.toml", FOLDER / "skills.toml", *files, *own_files]:
        digest.update(path.name.encode() + path.read_bytes())
    return Catalog(
        families={
            key: Family(key, item["name"], phrases(item["titles"]), frozenset(item["skills"]))
            for key, item in shared["families"].items()
        },
        stacks={name: phrases(items) for name, items in shared["stacks"].items()},
        roles=roles,
        aliases=aliases,
        plain_aliases={name: tuple(plain(way) for way in ways) for name, ways in aliases.items()},
        groups=groups,
        signature=digest.hexdigest(),
        problems=problems,
    )


def save_custom_role(name: str, titles: list[str], searches: list[str], exclude: list[str]) -> Role:
    """Write a role of the user's own as a file they can edit, share or contribute."""
    folder = custom_folder()
    if folder is None:
        raise CatalogError("there is no data folder")
    base = re.sub(r"[^a-z0-9]+", "_", plain(name)).strip("_")[:26] or "role"
    if not base[0].isalpha():
        base = f"role_{base}"[:26]
    key, number, taken = base, 2, get_catalog().roles
    while key.upper() in taken or (folder / f"{key}.toml").exists():
        key, number = f"{base}_{number}", number + 1
    data = {"name": name.strip(), "titles": titles, "searches": searches, "exclude": exclude}
    catalog = get_catalog()
    parse_role(key.upper(), data, {"families": {}, "stacks": {}, "exclude_sets": {}}, catalog.aliases, True)
    folder.mkdir(parents=True, exist_ok=True)
    # A JSON string or list of strings is also valid TOML.
    text = "".join(f"{field} = {json.dumps(value, ensure_ascii=False)}\n" for field, value in data.items())
    (folder / f"{key}.toml").write_text(text, encoding="utf-8")
    get_catalog.cache_clear()
    return get_catalog().roles[key.upper()]
