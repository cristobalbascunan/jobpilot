"""Following an application through its phases. Nothing here is ever sent to an employer."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.jobs import summary
from app.api.v1.schemas import ApplicationIn, ApplicationOut, ApplicationPatch
from app.core.database import get_db, utcnow
from app.core.security import current_user
from app.enums import ApplicationStatus
from app.modules.applications.models import Application, ApplicationEvent
from app.modules.jobs.models import Job
from app.modules.users.models import User

FOLLOW_UP_AFTER = timedelta(days=7)

router = APIRouter(prefix="/applications", tags=["applications"])


def _out(application: Application) -> ApplicationOut:
    data = {name: getattr(application, name) for name in ApplicationOut.model_fields if name != "job"}
    return ApplicationOut(job=summary(application.job), **data)


def _find(db: Session, user: User, application_id: int) -> Application:
    application = db.get(Application, application_id)
    if application is None or application.user_id != user.id:
        raise HTTPException(404, "Application not found")
    return application


def _enter(application: Application, status: ApplicationStatus) -> None:
    """Move to a phase and leave the next step that usually follows."""
    application.status = status
    application.events.append(ApplicationEvent(event_type=status, notes=""))
    if status.closed:
        application.next_step, application.next_followup_at = "", None
    elif status == ApplicationStatus.APPLIED:
        application.applied_at = application.applied_at or utcnow()
        if application.next_followup_at is None:
            application.next_step = application.next_step or "Ask for news"
            application.next_followup_at = utcnow() + FOLLOW_UP_AFTER


@router.get("", response_model=list[ApplicationOut])
def list_applications(db: Session = Depends(get_db), user: User = Depends(current_user)):
    found = db.scalars(select(Application).where(Application.user_id == user.id).order_by(Application.id))
    return [_out(application) for application in found.unique()]


@router.post("", response_model=ApplicationOut, status_code=201)
def create(body: ApplicationIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    job = db.get(Job, body.job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    job.dismissed = False
    application = Application(user_id=user.id, job=job, next_step="", contact="", events=[])
    _enter(application, body.status)
    if body.notes.strip():
        application.events.append(ApplicationEvent(event_type="NOTE", notes=body.notes.strip()))
    db.add(application)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "You are already following this job") from None
    return _out(application)


@router.patch("/{application_id}", response_model=ApplicationOut)
def update(
    application_id: int,
    body: ApplicationPatch,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Change only what is sent. `step_done` moves the next step to the history."""
    application = _find(db, user, application_id)
    if body.step_done:
        if not application.next_step and application.next_followup_at is None:
            raise HTTPException(422, "There is no next step to mark as done")
        done = application.next_step or "Follow-up"
        application.events.append(ApplicationEvent(event_type="STEP", notes=done))
        application.next_step, application.next_followup_at = "", None
    if body.status and body.status != application.status:
        _enter(application, body.status)
    for name in ("applied_at", "next_step", "next_followup_at", "contact"):
        if name in body.model_fields_set:
            value = getattr(body, name)
            setattr(application, name, value.strip() if isinstance(value, str) else value)
    if body.notes.strip():
        application.events.append(ApplicationEvent(event_type="NOTE", notes=body.notes.strip()))
    db.commit()
    return _out(application)


@router.delete("/{application_id}/events/{event_id}", response_model=ApplicationOut)
def delete_note(
    application_id: int, event_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    application = _find(db, user, application_id)
    event = next((e for e in application.events if e.id == event_id and e.event_type == "NOTE"), None)
    if event is None:
        raise HTTPException(404, "Note not found")
    application.events.remove(event)
    db.commit()
    return _out(application)


@router.delete("/{application_id}", status_code=204)
def stop_following(application_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Back to the search, as if it had never been marked. Its notes and history are deleted."""
    db.delete(_find(db, user, application_id))
    db.commit()
