"""Turn one source's RawJobs into rows. Running it twice with the same input changes nothing."""

import hashlib
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import extraction, llm
from app.ai.scoring import VERSION
from app.catalog import get_catalog
from app.catalog.skills import find_skills
from app.collectors.base import RawJob
from app.core.database import utcnow
from app.enums import JobStatus, SourceType, SpainEligibility
from app.modules.companies.models import Company
from app.modules.jobs.models import Job, JobSkill, JobSnapshot
from app.modules.preferences.service import Context, load_context
from app.modules.sources.models import JobSource

log = logging.getLogger(__name__)

# A source that suddenly returns nothing while it had this many postings is treated as broken.
EMPTY_GUARD = 5
# Company web pages: their terms do not allow passing the content on, so it never goes to the model.
PRIVATE = (SourceType.CAREERS_PAGE, SourceType.SUCCESSFACTORS)
BOARDS = (SourceType.HIMALAYAS, SourceType.JOBICY, SourceType.INFOJOBS)
PARTIAL_CLOSE_AFTER = timedelta(days=21)


@dataclass
class IngestStats:
    seen: int = 0
    new: int = 0
    changed: int = 0
    closed: int = 0


def _digest(*parts: object) -> str:
    return hashlib.sha256("\x1f".join(str(part) for part in parts).encode()).hexdigest()


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query)
        if not re.match(r"utm_|ref$|source$|gh_src$|lever-", key)
    ]
    return urlunsplit(("https", parts.netloc.lower(), parts.path.rstrip("/"), urlencode(sorted(query)), ""))


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9+#]+", text))


def fingerprint(company: str, title: str, locations: list[str]) -> str:
    # ATSs write places differently ("Madrid, Spain" / "Madrid"), so only the first city-like part counts.
    place = _plain(locations[0].split(",")[0]) if locations else ""
    return _digest(_plain(company), _plain(title), place.replace("remote", "").strip())


def _content_hash(raw: RawJob) -> str:
    return _digest(
        raw.title,
        raw.description_text,
        raw.description_html,
        raw.locations,
        raw.remote_hint,
        raw.employment_hint,
        raw.salary_min,
        raw.salary_max,
        raw.currency,
        raw.url,
    )


def _analyse(raw: RawJob, context: Context, private: bool) -> tuple[extraction.Extracted, dict]:
    data = extraction.extract(raw, context.own_skills)
    meta: dict = {"version": extraction.VERSION, "llm": "off", "evidence": {}}
    # Pay for the model only on postings that could actually be matched.
    if (
        llm.llm_enabled()
        and not private
        and context.roles & set(data.category_strength)
        and data.spain_eligibility != "NOT_ELIGIBLE"
        and data.remote_type in ("UNKNOWN", *context.preferences.work_modes)
    ):
        try:
            answer = llm.call_openai(raw.title, data.location, data.description)
            data, meta["evidence"] = llm.merge(data, answer, raw.title)
            meta["llm"] = "ok"
        except Exception as error:  # the rules result stands; retried on the next run
            log.warning("LLM extraction failed for %s: %s", raw.url, type(error).__name__)
            meta["llm"] = "failed"
    return data, meta


def _set_skills(job: Job, skills: dict[str, bool]) -> None:
    # Update in place: replacing the collection would insert before deleting and hit the unique key.
    current = {skill.skill: skill for skill in job.skills}
    for name, required in skills.items():
        if name in current:
            current[name].required = required
        else:
            job.skills.append(JobSkill(skill=name, required=required))
    for name, row in current.items():
        if name not in skills:
            job.skills.remove(row)


def _apply(
    job: Job,
    raw: RawJob,
    company: str,
    context: Context,
    *,
    company_country: str | None = None,
    private: bool = False,
) -> None:
    data, meta = _analyse(raw, context, private)
    if company_country == "ES" and data.spain_eligibility == "UNKNOWN":
        data.spain_eligibility = SpainEligibility.POSSIBLE
    job.title = raw.title.strip()[:500]
    job.url = raw.url
    job.canonical_url = canonical_url(raw.url)
    job.fingerprint = fingerprint(company, raw.title, raw.locations)
    job.description = data.description
    job.location = data.location
    job.remote_type = data.remote_type
    job.employment_type = data.employment_type
    job.spain_eligibility = data.spain_eligibility
    job.salary_min, job.salary_max, job.currency = data.salary_min, data.salary_max, data.currency
    job.salary_disclosed = bool(data.salary_min or data.salary_max)
    job.published_at = raw.published_at
    job.role_categories = list(data.category_strength)
    job.extraction = meta | {
        "experience_years": data.experience_years,
        "languages_required": data.languages_required,
        "category_strength": data.category_strength,
    }
    _set_skills(job, data.skills)


def reread_stored_jobs(db: Session, context: Context | None = None) -> bool:
    """After roles, skills or scoring rules changed, read the stored ads again. Nothing is downloaded."""
    context = context or load_context(db)
    signature = _digest(VERSION, get_catalog().signature, *context.own_skills)
    if context.preferences.catalog_signature == signature:
        return False
    for job in db.scalars(select(Job).where(Job.status == JobStatus.ACTIVE)):
        skills = find_skills(job.title, job.description, context.own_skills)
        if job.extraction.get("llm") == "ok":  # keep what only the model found
            skills = {row.skill: row.required for row in job.skills} | skills
        _set_skills(job, skills)
        strength = get_catalog().strengths(job.title, skills)
        job.role_categories = list(strength)
        job.extraction = job.extraction | {"category_strength": strength}
    context.preferences.catalog_signature = signature
    db.flush()
    return True


def _companies(db: Session, raw_jobs: list[RawJob]) -> dict[str, Company]:
    """Companies named by multi-company boards, created when new. Case differences are the same company."""
    names = {raw.company.strip()[:200] for raw in raw_jobs if raw.company and raw.company.strip()}
    known = {company.name.casefold(): company for company in db.scalars(select(Company))} if names else {}
    for name in sorted(names):
        if name.casefold() not in known:
            known[name.casefold()] = company = Company(name=name)
            db.add(company)
    db.flush()
    return known


def ingest_source(
    db: Session, source: JobSource, raw_jobs: list[RawJob], complete: bool = True
) -> IngestStats:
    stats = IngestStats(seen=len(raw_jobs))
    now = utcnow()
    existing = {job.external_id: job for job in db.scalars(select(Job).where(Job.source_id == source.id))}
    seen: set[str] = set()
    companies = _companies(db, raw_jobs)
    context = load_context(db)
    private = source.source_type in PRIVATE

    for raw in raw_jobs:
        company = companies.get((raw.company or "").strip()[:200].casefold(), source.company)
        if raw.external_id in seen:
            continue
        seen.add(raw.external_id)
        content_hash = _content_hash(raw)
        job = existing.get(raw.external_id)
        if job is None:
            job = Job(
                company_id=company.id,
                source_id=source.id,
                external_id=raw.external_id,
                content_hash=content_hash,
                first_seen_at=now,
                skills=[],
            )
            _apply(job, raw, company.name, context, company_country=company.country, private=private)
            db.add(job)
            stats.new += 1
        else:
            changed = job.content_hash != content_hash
            stale = job.extraction.get("version") != extraction.VERSION or (
                llm.llm_enabled() and job.extraction.get("llm") == "failed"
            )
            if changed or stale:
                before = job.description
                _apply(job, raw, company.name, context, company_country=company.country, private=private)
                job.content_hash = content_hash
                if changed:
                    stats.changed += 1
                    if before != job.description:
                        db.add(
                            JobSnapshot(
                                job_id=job.id, description_hash=_digest(before), previous_description=before
                            )
                        )
        job.status, job.closed_at, job.last_seen_at = JobStatus.ACTIVE, None, now

    active = [job for key, job in existing.items() if job.status == JobStatus.ACTIVE and key not in seen]
    if not complete:
        # Only a window of results was read: trust an absence once it has lasted.
        active = [job for job in active if now - job.last_seen_at > PARTIAL_CLOSE_AFTER]
    if raw_jobs or len(active) < EMPTY_GUARD:
        for job in active:
            job.status, job.closed_at = JobStatus.CLOSED, now
            stats.closed += 1
    else:
        log.warning("source %s returned no postings; keeping %d open", source.id, len(active))

    db.flush()
    return stats


def add_manual_job(
    db: Session, *, company_name: str, title: str, url: str, location: str, description: str
) -> Job:
    """A posting copied from a site that cannot be collected. Pasting the same one again updates it."""
    company = db.scalar(select(Company).where(Company.name == company_name)) or Company(name=company_name)
    source = db.scalar(select(JobSource).where(JobSource.source_type == SourceType.MANUAL))
    if source is None:
        source = JobSource(company=company, source_type=SourceType.MANUAL, identifier="manual", enabled=False)
        db.add(source)
    db.add(company)
    db.flush()
    raw = RawJob(
        external_id=_digest(url or f"{company_name}|{title}"),
        title=title,
        url=url,
        description_text=description,
        locations=[location] if location else [],
    )
    job = db.scalar(select(Job).where(Job.source_id == source.id, Job.external_id == raw.external_id))
    if job is None:
        job = Job(source_id=source.id, external_id=raw.external_id, first_seen_at=utcnow(), skills=[])
    job.company_id, job.content_hash, job.last_seen_at = company.id, _content_hash(raw), utcnow()
    job.status, job.closed_at, job.dismissed = JobStatus.ACTIVE, None, False
    _apply(job, raw, company_name, load_context(db))
    if not url:
        job.url = job.canonical_url = ""
    db.add(job)
    db.flush()
    db.refresh(job)
    return job


def mark_duplicates(db: Session) -> None:
    """The first active posting of a vacancy is canonical; the same one from another source points to it.

    Boards describe places their own way, so against a board the company and title are enough. The
    company's own posting always wins over a board's copy.
    """
    boards = set(db.scalars(select(JobSource.id).where(JobSource.source_type.in_(BOARDS))))
    jobs = db.scalars(
        select(Job).where(Job.status == JobStatus.ACTIVE).order_by(Job.first_seen_at, Job.id)
    ).all()
    by_url: dict[str, Job] = {}
    by_print: dict[str, Job] = {}
    by_name: dict[tuple[str, str], Job] = {}
    for job in sorted(jobs, key=lambda item: item.source_id in boards):  # stable: keeps the date order
        name = (_plain(job.company.name), _plain(job.title))
        original = (by_url.get(job.canonical_url) if job.canonical_url else None) or by_print.get(
            job.fingerprint
        )
        if original is None and job.source_id in boards:
            original = by_name.get(name)
        # Two postings with the same title on one board are two openings, not a duplicate.
        if original is not None and original.source_id != job.source_id:
            job.duplicate_of_id = original.id
        else:
            job.duplicate_of_id = None
            by_url.setdefault(job.canonical_url, job)
            by_print.setdefault(job.fingerprint, job)
            by_name.setdefault(name, job)
    db.flush()
