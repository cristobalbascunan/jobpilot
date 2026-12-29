from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.api.v1.schemas import (
    JobDetail,
    JobPatch,
    JobSummary,
    LetterIn,
    LetterOut,
    MatchOut,
    Page,
    RankedMatch,
)
from app.core.database import get_db
from app.core.security import current_user
from app.enums import FilterOutcome, JobStatus, RemoteType
from app.modules.companies.models import Company
from app.modules.documents.letter import draft, language_of
from app.modules.documents.models import CoverLetter
from app.modules.jobs.models import Job
from app.modules.matching.models import JobMatch
from app.modules.matching.service import match_job
from app.modules.preferences.service import get_preferences
from app.modules.profiles.models import JobProfile
from app.modules.users.models import User

router = APIRouter(tags=["jobs"])


def summary(job: Job) -> JobSummary:
    data = {name: getattr(job, name) for name in JobSummary.model_fields if name not in ("company", "source")}
    return JobSummary(company=job.company.name, source=job.source.source_type, **data)


def match_out(match: JobMatch, profile_name: str) -> MatchOut:
    data = {name: getattr(match, name) for name in MatchOut.model_fields if name != "profile_name"}
    return MatchOut(profile_name=profile_name, **data)


def _job(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


def _profiles(db: Session, user: User) -> list[JobProfile]:
    return list(db.scalars(select(JobProfile).where(JobProfile.user_id == user.id)))


def _search(text: str):
    return or_(Job.title.icontains(text, autoescape=True), Job.description.icontains(text, autoescape=True))


@router.get("/jobs", response_model=Page)
def list_jobs(
    q: str | None = Query(None, max_length=200),
    company: str | None = None,
    remote_type: RemoteType | None = None,
    category: str | None = Query(None, pattern="^[A-Z0-9_]+$"),
    status: JobStatus = JobStatus.ACTIVE,
    dismissed: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    query = select(Job).where(Job.status == status, Job.dismissed == dismissed, Job.duplicate_of_id.is_(None))
    if q:
        query = query.where(_search(q))
    if company:
        query = query.join(Company).where(Company.name.icontains(company, autoescape=True))
    if remote_type:
        query = query.where(Job.remote_type == remote_type)
    if category:
        # The column is a short JSON list of role keys; a text match on the quoted value is exact.
        query = query.where(cast(Job.role_categories, String).contains(f'"{category}"'))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    jobs = db.scalars(query.order_by(Job.first_seen_at.desc(), Job.id.desc()).limit(limit).offset(offset))
    return Page(total=total, items=[summary(job) for job in jobs.unique()])


@router.get("/jobs/{job_id}", response_model=JobDetail)
def job_detail(job_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    job = _job(db, job_id)
    rows = db.execute(
        select(JobMatch, JobProfile.name)
        .join(JobProfile, JobProfile.id == JobMatch.profile_id)
        .where(JobMatch.job_id == job.id, JobProfile.user_id == user.id)
        .order_by(JobMatch.rank_score.desc())
    )
    return JobDetail(
        **summary(job).model_dump(),
        description=job.description,
        published_at=job.published_at,
        closed_at=job.closed_at,
        skills=job.skills,
        extraction=job.extraction,
        matches=[match_out(match, name) for match, name in rows],
    )


@router.patch("/jobs/{job_id}", response_model=JobSummary)
def update_job(job_id: int, body: JobPatch, db: Session = Depends(get_db), _: User = Depends(current_user)):
    job = _job(db, job_id)
    job.dismissed = body.dismissed
    db.commit()
    return summary(job)


@router.post("/jobs/{job_id}/match", response_model=list[MatchOut])
def rematch(job_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    profiles = _profiles(db, user)
    matches = match_job(db, _job(db, job_id), profiles)
    db.commit()
    names = {profile.id: profile.name for profile in profiles}
    return [match_out(match, names[match.profile_id]) for match in matches]


@router.get("/matches", response_model=list[RankedMatch])
def ranked(
    min_score: float = Query(60, ge=0, le=100),
    profile_id: int | None = None,
    include_rejected: bool = False,
    limit: int = Query(50, ge=1, le=2000),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    query = (
        select(JobMatch, JobProfile.name, Job)
        .join(JobProfile, JobProfile.id == JobMatch.profile_id)
        .join(Job, Job.id == JobMatch.job_id)
        .where(
            JobProfile.user_id == user.id,
            JobMatch.score >= min_score,
            Job.status == JobStatus.ACTIVE,
            Job.dismissed.is_(False),
            Job.duplicate_of_id.is_(None),
        )
        .order_by(JobMatch.rank_score.desc(), Job.id)
        .limit(limit)
    )
    if profile_id is not None:
        query = query.where(JobMatch.profile_id == profile_id)
    if not include_rejected:
        query = query.where(JobMatch.outcome != FilterOutcome.REJECT)
    return [
        RankedMatch(job=summary(job), match=match_out(match, name))
        for match, name, job in db.execute(query).unique()
    ]


def _letter(db: Session, job_id: int, language: str) -> CoverLetter | None:
    return db.scalar(
        select(CoverLetter).where(CoverLetter.job_id == job_id, CoverLetter.language == language)
    )


@router.get("/jobs/{job_id}/cover-letter", response_model=LetterOut)
def get_letter(
    job_id: int,
    language: Literal["es", "en"] | None = None,
    fresh: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """The saved letter, or a new draft. A draft is not stored until it is saved."""
    job = _job(db, job_id)
    language = language or language_of(job.description)
    saved = None if fresh else _letter(db, job_id, language)
    if saved:
        return LetterOut(language=language, text=saved.text, saved=True)
    profiles = _profiles(db, user)
    if not profiles:
        raise HTTPException(409, "Create a profile first")
    strength = job.extraction.get("category_strength", {})
    profile = max(profiles, key=lambda item: strength.get(item.category, 0))
    return LetterOut(language=language, text=draft(job, profile, get_preferences(db), language), saved=False)


@router.put("/jobs/{job_id}/cover-letter", response_model=LetterOut)
def save_letter(job_id: int, body: LetterIn, db: Session = Depends(get_db), _: User = Depends(current_user)):
    _job(db, job_id)
    letter = _letter(db, job_id, body.language)
    if letter:
        letter.text = body.text
    else:
        db.add(CoverLetter(job_id=job_id, language=body.language, text=body.text))
    db.commit()
    return LetterOut(language=body.language, text=body.text, saved=True)
