from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class JobProfile(Base):
    __tablename__ = "job_profiles"
    __table_args__ = (UniqueConstraint("user_id", "category", name="uq_job_profiles_user_category"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(32))
    years_experience: Mapped[float]
    target_salary_min: Mapped[int]
    target_salary_max: Mapped[int]

    skills: Mapped[list["ProfileSkill"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class ProfileSkill(Base):
    __tablename__ = "profile_skills"
    __table_args__ = (UniqueConstraint("profile_id", "skill", name="uq_profile_skills_profile_skill"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id", ondelete="CASCADE"), index=True)
    skill: Mapped[str] = mapped_column(String(80))
    proficiency: Mapped[str] = mapped_column(String(16))
    evidence: Mapped[str] = mapped_column(Text, default="")
