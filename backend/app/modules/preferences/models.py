from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, JsonType


class Preferences(Base):
    """What the user accepts and how they present themselves. One row; it applies to every role."""

    __tablename__ = "preferences"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), default="")
    work_modes: Mapped[list] = mapped_column(JsonType, default=lambda: ["FULLY_REMOTE"])
    contracts: Mapped[list] = mapped_column(JsonType, default=lambda: ["PERMANENT"])
    places: Mapped[list] = mapped_column(JsonType, default=list)
    languages: Mapped[list] = mapped_column(JsonType, default=lambda: ["English", "Spanish"])
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    ignore_salary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # {"es": {"about": "...", "closing": "...", "roles": {"SOME_ROLE": "replaces about"}}, "en": {...}}
    letters: Mapped[dict] = mapped_column(JsonType, default=dict)
    # Version of the roles and skills that the stored jobs were last read with.
    catalog_signature: Mapped[str] = mapped_column(String(64), default="")
