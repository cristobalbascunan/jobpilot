from sqlalchemy.orm import Session

from app.catalog import get_catalog
from app.modules.jobs.ingest import reread_stored_jobs
from app.modules.matching.service import match_all
from app.modules.profiles.models import JobProfile, ProfileSkill


def new_profile(user_id: int, category: str, years: float, salary: tuple[int, int], skills) -> JobProfile:
    return JobProfile(
        user_id=user_id,
        name=get_catalog().roles[category].name,
        category=category,
        years_experience=years,
        target_salary_min=salary[0],
        target_salary_max=salary[1],
        skills=[
            ProfileSkill(skill=s.skill.strip(), proficiency=s.proficiency, evidence=s.evidence)
            for s in skills
        ],
    )


def rescore(db: Session) -> None:
    """Call after anything in the profile or the preferences changed."""
    db.flush()
    db.expire_all()
    reread_stored_jobs(db)
    match_all(db)
    db.commit()
