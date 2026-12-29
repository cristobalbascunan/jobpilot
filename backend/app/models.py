"""Import every model so that Base.metadata is complete (the app and the tests)."""

from app.core.database import Base
from app.modules.applications.models import Application, ApplicationEvent
from app.modules.companies.models import Company
from app.modules.documents.models import CoverLetter
from app.modules.jobs.models import Job, JobSkill, JobSnapshot
from app.modules.matching.models import JobMatch, JobMatchHistory
from app.modules.preferences.models import Preferences
from app.modules.profiles.models import JobProfile, ProfileSkill
from app.modules.sources.models import CollectionError, CollectionRun, JobSource
from app.modules.users.models import User

__all__ = [
    "Application",
    "ApplicationEvent",
    "Base",
    "CollectionError",
    "CollectionRun",
    "Company",
    "CoverLetter",
    "Job",
    "JobMatch",
    "JobMatchHistory",
    "JobProfile",
    "JobSkill",
    "JobSnapshot",
    "JobSource",
    "Preferences",
    "ProfileSkill",
    "User",
]
