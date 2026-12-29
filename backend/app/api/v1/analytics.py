from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.schemas import Overview
from app.core.database import get_db, utcnow
from app.core.security import current_user
from app.enums import FilterOutcome, JobStatus
from app.modules.applications.models import Application
from app.modules.jobs.models import Job
from app.modules.matching.models import JobMatch
from app.modules.profiles.models import JobProfile
from app.modules.sources.models import JobSource
from app.modules.users.models import User

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview", response_model=Overview)
def overview(db: Session = Depends(get_db), user: User = Depends(current_user)):
    live = (Job.status == JobStatus.ACTIVE, Job.duplicate_of_id.is_(None))
    high = db.scalar(
        select(func.count(func.distinct(JobMatch.job_id)))
        .join(JobProfile, JobProfile.id == JobMatch.profile_id)
        .join(Job, Job.id == JobMatch.job_id)
        .where(
            JobProfile.user_id == user.id,
            JobMatch.score >= 75,
            JobMatch.outcome != FilterOutcome.REJECT,
            *live,
        )
    )
    statuses = db.execute(
        select(Application.status, func.count())
        .where(Application.user_id == user.id)
        .group_by(Application.status)
    )
    return Overview(
        active_jobs=db.scalar(select(func.count(Job.id)).where(*live)),
        new_last_24h=db.scalar(
            select(func.count(Job.id)).where(Job.first_seen_at >= utcnow() - timedelta(hours=24), *live)
        ),
        high_matches=high,
        applications_by_status=dict(statuses.all()),
        failing_sources=db.scalar(
            select(func.count(JobSource.id)).where(JobSource.enabled, JobSource.consecutive_failures > 0)
        ),
    )
