from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.scoring import score_job
from app.core.database import utcnow
from app.enums import JobStatus
from app.modules.jobs.models import Job
from app.modules.matching.models import JobMatch, JobMatchHistory
from app.modules.preferences.service import get_preferences
from app.modules.profiles.models import JobProfile


def match_job(db: Session, job: Job, profiles: list[JobProfile]) -> list[JobMatch]:
    """Score the job against every profile whose role it fits; drop matches that no longer apply."""
    existing = {
        match.profile_id: match for match in db.scalars(select(JobMatch).where(JobMatch.job_id == job.id))
    }
    preferences = get_preferences(db)
    matches = []
    for profile in profiles:
        if profile.category not in job.role_categories:
            continue
        result = score_job(job, profile, preferences)
        match = existing.pop(profile.id, None)
        changed = match is None or (match.score, match.confidence, match.outcome) != (
            result.score,
            result.confidence,
            result.outcome,
        )
        if match is None:
            match = JobMatch(job_id=job.id, profile_id=profile.id)
            db.add(match)
        match.score, match.confidence, match.rank_score = result.score, result.confidence, result.rank_score
        match.outcome, match.breakdown, match.explanation = (
            result.outcome,
            result.breakdown,
            result.explanation,
        )
        if changed:
            match.computed_at = utcnow()
            db.flush()
            db.add(
                JobMatchHistory(
                    match_id=match.id,
                    score=match.score,
                    confidence=match.confidence,
                    outcome=match.outcome,
                    computed_at=match.computed_at,
                )
            )
        matches.append(match)
    profile_ids = {profile.id for profile in profiles}
    stale = [match.id for profile_id, match in existing.items() if profile_id in profile_ids]
    if stale:
        db.execute(delete(JobMatch).where(JobMatch.id.in_(stale)))
    db.flush()
    return matches


def match_all(db: Session) -> int:
    profiles = list(db.scalars(select(JobProfile)))
    jobs = db.scalars(select(Job).where(Job.status == JobStatus.ACTIVE, Job.duplicate_of_id.is_(None)))
    return sum(len(match_job(db, job, profiles)) for job in jobs.unique())
