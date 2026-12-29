from enum import StrEnum


class SourceType(StrEnum):
    GREENHOUSE = "GREENHOUSE"
    LEVER = "LEVER"
    ASHBY = "ASHBY"
    SMARTRECRUITERS = "SMARTRECRUITERS"
    TEAMTAILOR = "TEAMTAILOR"
    PERSONIO = "PERSONIO"
    WORKABLE = "WORKABLE"
    WORKDAY = "WORKDAY"
    SUCCESSFACTORS = "SUCCESSFACTORS"
    CAREERS_PAGE = "CAREERS_PAGE"
    HIMALAYAS = "HIMALAYAS"
    JOBICY = "JOBICY"
    INFOJOBS = "INFOJOBS"
    MANUAL = "MANUAL"  # pasted by hand; never collected


class RemoteType(StrEnum):
    FULLY_REMOTE = "FULLY_REMOTE"
    HYBRID = "HYBRID"
    ONSITE = "ONSITE"
    UNKNOWN = "UNKNOWN"


class EmploymentType(StrEnum):
    PERMANENT = "PERMANENT"
    FIXED_TERM = "FIXED_TERM"
    CONTRACTOR = "CONTRACTOR"
    UNKNOWN = "UNKNOWN"


class SpainEligibility(StrEnum):
    CONFIRMED = "CONFIRMED"
    POSSIBLE = "POSSIBLE"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    UNKNOWN = "UNKNOWN"


class JobStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class Proficiency(StrEnum):
    PROFESSIONAL = "PROFESSIONAL"
    PERSONAL = "PERSONAL"
    STUDIED = "STUDIED"
    UNVERIFIED = "UNVERIFIED"


class FilterOutcome(StrEnum):
    PASS = "PASS"
    FLAG = "FLAG"
    REJECT = "REJECT"


class ApplicationStatus(StrEnum):
    """The phases of an application, in order, and the ways it can end."""

    INTERESTED = "INTERESTED"
    PREPARING = "PREPARING"
    APPLIED = "APPLIED"
    INTERVIEW = "INTERVIEW"
    OFFER = "OFFER"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    NO_ANSWER = "NO_ANSWER"
    WITHDRAWN = "WITHDRAWN"

    @property
    def closed(self) -> bool:
        return self in (self.ACCEPTED, self.REJECTED, self.NO_ANSWER, self.WITHDRAWN)
