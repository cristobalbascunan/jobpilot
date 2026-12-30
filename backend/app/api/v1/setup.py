"""First start, preferences and the list of roles."""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.ai.extraction import LANGUAGES
from app.api.v1.schemas import PreferencesIn, RoleIn, RoleOut, SetupIn
from app.catalog import CatalogError, get_catalog, save_custom_role
from app.catalog.skills import find_skills
from app.core.database import get_db
from app.core.security import current_user
from app.enums import FilterOutcome, JobStatus
from app.modules.documents.cv import MAX_BYTES, CvError, cv_text
from app.modules.jobs.models import Job, JobSkill
from app.modules.matching.models import JobMatch
from app.modules.preferences.models import Preferences
from app.modules.preferences.service import get_preferences
from app.modules.profiles.models import JobProfile
from app.modules.profiles.service import new_profile, rescore
from app.modules.users.models import User

router = APIRouter(tags=["setup"])


def _apply(preferences: Preferences, body: PreferencesIn) -> None:
    for name, value in body.model_dump().items():
        setattr(preferences, name, value)


@router.get("/roles")
def list_roles():
    catalog = get_catalog()
    return {
        "families": {key: family.name for key, family in catalog.families.items()},
        "roles": [RoleOut.model_validate(role) for role in catalog.roles.values()],
        "skills": sorted(catalog.aliases, key=str.casefold),
        # Other ways to write each skill, so that "postgres" is saved as "PostgreSQL".
        "also": {way: name for name, ways in catalog.plain_aliases.items() for way in ways},
        "languages": list(LANGUAGES),
        "problems": catalog.problems,
    }


@router.post("/roles", response_model=RoleOut, status_code=201)
def create_role(body: RoleIn):
    try:
        return save_custom_role(body.name, body.titles, body.searches, body.exclude)
    except CatalogError as error:
        raise HTTPException(422, str(error)) from None


@router.get("/skills/wanted")
def wanted_skills(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The skills that the jobs found for the user ask for, the most frequent first."""
    roles = list(db.scalars(select(JobProfile.category).where(JobProfile.user_id == user.id)))
    fitting = (
        select(JobMatch.job_id)
        .join(Job, Job.id == JobMatch.job_id)
        .where(
            JobMatch.outcome != FilterOutcome.REJECT,
            Job.status == JobStatus.ACTIVE,
            Job.duplicate_of_id.is_(None),
        )
    )
    count = func.count(JobSkill.job_id)
    rows = db.execute(
        select(JobSkill.skill, count)
        .where(JobSkill.job_id.in_(fitting))
        .group_by(JobSkill.skill)
        .order_by(count.desc(), JobSkill.skill)
    )
    catalog = get_catalog()
    return [
        {"skill": skill, "jobs": jobs}
        for skill, jobs in rows
        if any(catalog.counts_for(skill, role) for role in roles)
    ]


@router.post("/skills/from-cv")
async def skills_from_cv(request: Request, roles: str = ""):
    """The known skills named in a CV that count for these roles. The file is read and forgotten."""
    if int(request.headers.get("content-length") or 0) > MAX_BYTES:
        raise HTTPException(413, "That file is too big")
    data = await request.body()

    def read() -> list[str]:
        return list(find_skills("", cv_text(data)))

    try:
        found = await run_in_threadpool(read)
    except CvError as error:
        raise HTTPException(422, str(error)) from None
    keys, catalog = [key for key in roles.split(",") if key], get_catalog()
    return [skill for skill in found if not keys or any(catalog.counts_for(skill, key) for key in keys)]


@router.get("/preferences", response_model=PreferencesIn)
def read_preferences(db: Session = Depends(get_db)):
    return get_preferences(db)


@router.put("/preferences", response_model=PreferencesIn)
def write_preferences(body: PreferencesIn, db: Session = Depends(get_db)):
    preferences = get_preferences(db)
    _apply(preferences, body)
    rescore(db)
    return preferences


@router.post("/setup", status_code=201)
def setup(body: SetupIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """The answers of the first start, all at once: either everything is saved or nothing is."""
    if db.scalar(select(JobProfile.id).limit(1)):
        raise HTTPException(409, "JobPilot is already set up. Change it in Profile")
    _apply(get_preferences(db), body.preferences)
    salary = body.target_salary_min, body.target_salary_max
    for role in body.roles:
        db.add(new_profile(user.id, role.category, role.years_experience, salary, body.skills))
    rescore(db)
    return {"ok": True}
