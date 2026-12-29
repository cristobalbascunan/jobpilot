from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import ProfileIn, ProfileOut, ProfileUpdate
from app.core.database import get_db
from app.core.security import current_user
from app.modules.profiles.models import JobProfile, ProfileSkill
from app.modules.profiles.service import new_profile, rescore
from app.modules.users.models import User

router = APIRouter(prefix="/profiles", tags=["profiles"])


def _mine(db: Session, user: User) -> list[JobProfile]:
    return list(db.scalars(select(JobProfile).where(JobProfile.user_id == user.id).order_by(JobProfile.id)))


def _find(db: Session, user: User, profile_id: int) -> JobProfile:
    profile = db.get(JobProfile, profile_id)
    if profile is None or profile.user_id != user.id:
        raise HTTPException(404, "Profile not found")
    return profile


@router.get("", response_model=list[ProfileOut])
def list_profiles(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _mine(db, user)


@router.post("", response_model=ProfileOut, status_code=201)
def create_profile(body: ProfileIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if any(profile.category == body.category for profile in _mine(db, user)):
        raise HTTPException(409, "You already have that role")
    salary = body.target_salary_min, body.target_salary_max
    profile = new_profile(user.id, body.category, body.years_experience, salary, body.skills)
    db.add(profile)
    rescore(db)
    return profile


@router.put("/{profile_id}", response_model=ProfileOut)
def update_profile(
    profile_id: int,
    body: ProfileUpdate,
    score: bool = True,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """`score=false` leaves the jobs as they are, for when another role is saved right after."""
    profile = _find(db, user, profile_id)
    wanted = {skill.skill.strip().casefold(): skill for skill in body.skills}
    profile.years_experience = body.years_experience
    profile.target_salary_min, profile.target_salary_max = body.target_salary_min, body.target_salary_max
    for row in list(profile.skills):
        new = wanted.pop(row.skill.casefold(), None)
        if new is None:
            profile.skills.remove(row)
        else:
            row.proficiency, row.evidence = new.proficiency, new.evidence
    profile.skills += [
        ProfileSkill(skill=s.skill.strip(), proficiency=s.proficiency, evidence=s.evidence)
        for s in wanted.values()
    ]
    if score:
        rescore(db)
    else:
        db.commit()
    return profile


@router.delete("/{profile_id}", status_code=204)
def delete_profile(profile_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Stop looking for a role. Jobs and applications stay; only its scores go."""
    profile = _find(db, user, profile_id)
    if len(_mine(db, user)) == 1:
        raise HTTPException(409, "Keep at least one role. Add another one first")
    db.delete(profile)
    rescore(db)
