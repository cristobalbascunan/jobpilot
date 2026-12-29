from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, JsonType, UTCDateTime, utcnow


class JobMatch(Base):
    __tablename__ = "job_matches"
    __table_args__ = (UniqueConstraint("job_id", "profile_id", name="uq_job_matches_job_profile"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id", ondelete="CASCADE"), index=True)
    score: Mapped[float]
    confidence: Mapped[float]
    rank_score: Mapped[float] = mapped_column(index=True)
    outcome: Mapped[str] = mapped_column(String(8), index=True)
    breakdown: Mapped[dict] = mapped_column(JsonType)
    explanation: Mapped[dict] = mapped_column(JsonType)
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class JobMatchHistory(Base):
    __tablename__ = "job_match_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("job_matches.id", ondelete="CASCADE"), index=True)
    score: Mapped[float]
    confidence: Mapped[float]
    outcome: Mapped[str] = mapped_column(String(8))
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime)
