from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog import Scope, get_catalog
from app.modules.preferences.models import Preferences
from app.modules.profiles.models import JobProfile
from app.modules.users.models import User


def get_preferences(db: Session) -> Preferences:
    preferences = db.scalar(select(Preferences))
    if preferences is None:
        user_id = db.scalar(select(User.id))
        preferences = Preferences(
            user_id=user_id,
            full_name="",
            work_modes=["FULLY_REMOTE"],
            contracts=["PERMANENT"],
            places=[],
            languages=["English", "Spanish"],
            currency="EUR",
            ignore_salary=False,
            letters={},
            catalog_signature="",
        )
        if user_id is not None:
            db.add(preferences)
            db.flush()
    return preferences


@dataclass(frozen=True)
class Context:
    """What reading a job ad depends on, besides the ad."""

    preferences: Preferences
    roles: frozenset[str]
    own_skills: tuple[str, ...]

    def scope(self) -> Scope:
        return get_catalog().scope(sorted(self.roles), self.preferences.work_modes == ["FULLY_REMOTE"])


def load_context(db: Session) -> Context:
    catalog = get_catalog()
    profiles = list(db.scalars(select(JobProfile)))
    names = {skill.skill.strip() for profile in profiles for skill in profile.skills}
    return Context(
        preferences=get_preferences(db),
        roles=frozenset(profile.category for profile in profiles),
        own_skills=tuple(sorted(name for name in names if name and not catalog.canonical_skill(name))),
    )
