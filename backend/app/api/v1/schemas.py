from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.extraction import LANGUAGES
from app.catalog import get_catalog
from app.enums import ApplicationStatus, Proficiency, SourceType


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SkillOut(Out):
    skill: str
    required: bool


class MatchOut(Out):
    job_id: int
    profile_id: int
    profile_name: str
    score: float
    confidence: float
    rank_score: float
    outcome: str
    breakdown: dict
    explanation: dict
    computed_at: datetime


class JobSummary(Out):
    id: int
    title: str
    company: str
    source: str
    location: str
    url: str
    remote_type: str
    employment_type: str
    spain_eligibility: str
    salary_disclosed: bool
    salary_min: int | None
    salary_max: int | None
    currency: str | None
    role_categories: list[str]
    status: str
    dismissed: bool
    first_seen_at: datetime


class JobDetail(JobSummary):
    description: str
    published_at: datetime | None
    closed_at: datetime | None
    skills: list[SkillOut]
    matches: list[MatchOut] = []
    extraction: dict


class Page(BaseModel):
    total: int
    items: list[JobSummary]


class RankedMatch(BaseModel):
    job: JobSummary
    match: MatchOut


class JobPatch(BaseModel):
    dismissed: bool


class SkillIn(Out):
    skill: str = Field(min_length=1, max_length=80)
    proficiency: Proficiency
    evidence: str = ""


def _different(skills: list[SkillIn]) -> list[SkillIn]:
    if len({skill.skill.strip().casefold() for skill in skills}) != len(skills):
        raise ValueError("A skill is listed twice")
    return skills


def _known(category: str) -> str:
    if category not in get_catalog().roles:
        raise ValueError("There is no such role")
    return category


class ProfileUpdate(BaseModel):
    years_experience: float = Field(ge=0, le=60)
    target_salary_min: int = Field(gt=0, le=1_000_000)
    target_salary_max: int = Field(gt=0, le=1_000_000)
    skills: list[SkillIn]

    _skills = field_validator("skills")(_different)


class ProfileIn(ProfileUpdate):
    category: str

    _category = field_validator("category")(_known)


class ProfileOut(Out):
    id: int
    name: str
    category: str
    years_experience: float
    target_salary_min: int
    target_salary_max: int
    skills: list[SkillIn]


class RoleOut(Out):
    key: str
    name: str
    family: str
    experimental: bool
    custom: bool
    skills: list[str]
    searches: list[str]


Phrase = Annotated[str, Field(min_length=2, max_length=80)]


class RoleIn(BaseModel):
    """A role JobPilot does not know yet, described with the words its job titles use."""

    name: str = Field(min_length=2, max_length=120)
    titles: list[Phrase] = Field(min_length=1, max_length=30)
    searches: list[Phrase] = Field(min_length=1, max_length=5)
    exclude: list[Phrase] = Field(default=[], max_length=30)


class LetterText(BaseModel):
    about: str = Field("", max_length=5000)
    closing: str = Field("", max_length=1000)
    roles: dict[str, Annotated[str, Field(max_length=5000)]] = {}


class PreferencesIn(Out):
    full_name: str = Field("", max_length=120)
    work_modes: list[Literal["FULLY_REMOTE", "HYBRID", "ONSITE"]] = Field(min_length=1)
    contracts: list[Literal["PERMANENT", "FIXED_TERM", "CONTRACTOR"]] = Field(min_length=1)
    places: list[Annotated[str, Field(min_length=2, max_length=80)]] = Field(default=[], max_length=20)
    languages: list[str]
    currency: Literal["EUR", "USD", "GBP"] = "EUR"
    ignore_salary: bool = False
    letters: dict[Literal["es", "en"], LetterText] = {}

    @field_validator("work_modes", "contracts", "places", "languages")
    @classmethod
    def _once(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(value.strip() for value in values))

    @field_validator("languages")
    @classmethod
    def _languages(cls, values: list[str]) -> list[str]:
        if unknown := set(values) - set(LANGUAGES):
            raise ValueError(f"unknown language: {', '.join(sorted(unknown))}")
        return values


class RoleYears(BaseModel):
    category: str
    years_experience: float = Field(ge=0, le=60)

    _category = field_validator("category")(_known)


class SetupIn(BaseModel):
    roles: list[RoleYears] = Field(min_length=1, max_length=10)
    skills: list[SkillIn]
    target_salary_min: int = Field(gt=0, le=1_000_000)
    target_salary_max: int = Field(gt=0, le=1_000_000)
    preferences: PreferencesIn

    _skills = field_validator("skills")(_different)

    @model_validator(mode="after")
    def _roles_once(self):
        if len({role.category for role in self.roles}) != len(self.roles):
            raise ValueError("A role is listed twice")
        return self


class LetterOut(BaseModel):
    language: str
    text: str
    saved: bool


class LetterIn(BaseModel):
    language: Literal["es", "en"]
    text: str = Field(min_length=1, max_length=20_000)


class SourceIn(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    source_type: SourceType
    identifier: str = Field(min_length=1, max_length=200)


class SourceOut(Out):
    id: int
    company: str
    source_type: str
    identifier: str
    enabled: bool
    last_checked_at: datetime | None
    last_success_at: datetime | None
    consecutive_failures: int


class SourcePatch(BaseModel):
    enabled: bool


class RunOut(Out):
    id: int
    started_at: datetime
    finished_at: datetime | None
    sources_total: int
    sources_failed: int
    jobs_seen: int
    jobs_new: int
    jobs_changed: int
    jobs_closed: int


class ApplicationIn(BaseModel):
    job_id: int
    status: ApplicationStatus = ApplicationStatus.INTERESTED
    notes: str = Field("", max_length=5000)


class ApplicationPatch(BaseModel):
    status: ApplicationStatus | None = None
    applied_at: AwareDatetime | None = None
    next_step: str = Field("", max_length=200)
    next_followup_at: AwareDatetime | None = None
    step_done: bool = False
    contact: str = Field("", max_length=300)
    notes: str = Field("", max_length=5000)


class EventOut(Out):
    id: int
    event_type: str
    notes: str
    created_at: datetime


class ApplicationOut(Out):
    id: int
    job_id: int
    job: JobSummary
    status: str
    applied_at: datetime | None
    next_step: str
    next_followup_at: datetime | None
    contact: str
    events: list[EventOut]


class Overview(BaseModel):
    active_jobs: int
    new_last_24h: int
    high_matches: int
    applications_by_status: dict[str, int]
    failing_sources: int
