from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import RunOut, SourceIn, SourceOut, SourcePatch
from app.collectors.base import CollectorError
from app.collectors.registry import COLLECTORS
from app.core.database import get_db
from app.core.security import current_user
from app.modules.sources.models import CollectionRun, JobSource
from app.modules.sources.service import register_source

router = APIRouter(dependencies=[Depends(current_user)], tags=["collection"])


def _out(source: JobSource) -> SourceOut:
    data = {name: getattr(source, name) for name in SourceOut.model_fields if name != "company"}
    return SourceOut(company=source.company.name, **data)


@router.get("/sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    return [_out(source) for source in db.scalars(select(JobSource).order_by(JobSource.id))]


@router.post("/sources", response_model=SourceOut, status_code=201)
def create_source(body: SourceIn, response: Response, db: Session = Depends(get_db)):
    if body.source_type not in COLLECTORS:
        raise HTTPException(422, "This kind of source cannot be collected")
    try:
        source, created = register_source(db, body.company_name, body.source_type, body.identifier)
    except CollectorError as error:
        raise HTTPException(422, str(error)) from None
    if not created:
        response.status_code = 200
    return _out(source)


@router.patch("/sources/{source_id}", response_model=SourceOut)
def switch_source(source_id: int, body: SourcePatch, db: Session = Depends(get_db)):
    source = db.get(JobSource, source_id)
    if source is None or source.source_type not in COLLECTORS:
        raise HTTPException(404, "Source not found")
    source.enabled = body.enabled
    db.commit()
    return _out(source)


@router.get("/collection/runs", response_model=list[RunOut])
def runs(db: Session = Depends(get_db)):
    return list(db.scalars(select(CollectionRun).order_by(CollectionRun.id.desc()).limit(30)))
