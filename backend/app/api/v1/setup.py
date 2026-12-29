"""First start, preferences and the list of roles."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction import LANGUAGES
from app.api.v1.schemas import PreferencesIn, RoleIn, RoleOut, SetupIn
from app.catalog import CatalogError, get_catalog, save_custom_role
from app.core.database import get_db
from app.core.security import current_user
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
        "languages": list(LANGUAGES),
        "problems": catalog.problems,
    }


@router.post("/roles", response_model=RoleOut, status_code=201)
def create_role(body: RoleIn):
    try:
        return save_custom_role(body.name, body.titles, body.searches, body.exclude)
    except CatalogError as error:
        raise HTTPException(422, str(error)) from None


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
