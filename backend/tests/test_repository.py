"""Nothing personal or secret in the files that are published."""

import json
import re
from pathlib import Path

import pytest

from app.collectors.registry import COLLECTORS

ROOT = Path(__file__).resolve().parents[2]
SKIP = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"}
FORBIDDEN = {
    "an email address": r"[\w.+-]+@(?!localhost\b)[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}",
    "a Spanish phone number": r"\+34[\s-]?\d{3}[\s-]?\d{2,3}[\s-]?\d{2,3}",
    "a home folder": r"[A-Z]:[\\/]+Users[\\/]+\w+",
    "an API key": r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})",
}


def published():
    for path in ROOT.rglob("*"):
        if path.is_file() and not SKIP & set(path.relative_to(ROOT).parts) and path.name != ".env":
            yield path


@pytest.mark.parametrize("what", FORBIDDEN)
def test_no_personal_data(what):
    for path in published():
        if path.suffix in (".png", ".db", ".log"):
            continue
        found = re.search(FORBIDDEN[what], path.read_text(encoding="utf-8"))
        assert not found, f"{path.relative_to(ROOT)} contains {what}: {found.group()}"


def test_only_expected_kinds_of_files():
    kinds = {path.suffix for path in published()} - {".db", ".log"}
    assert kinds <= {".py", ".toml", ".json", ".txt", ".md", ".html", ".yml", ".ps1", ".png", ""}


def test_the_company_list_is_valid():
    entries = json.loads((ROOT / "backend" / "sources.json").read_text(encoding="utf-8"))
    for entry in entries:
        assert set(entry) <= {"company", "type", "identifier", "country", "enabled", "note"}
        COLLECTORS[entry["type"]].validate(entry["identifier"])
    assert len({(entry["type"], entry["identifier"]) for entry in entries}) == len(entries)
