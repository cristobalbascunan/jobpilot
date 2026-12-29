from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.users.models import User


def current_user(db: Session = Depends(get_db)) -> User:
    """The only user. Requests are authorised by the per-launch token in app.desktop."""
    return db.scalar(select(User))
