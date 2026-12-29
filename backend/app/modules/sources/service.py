from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.registry import COLLECTORS
from app.enums import SourceType
from app.modules.companies.models import Company
from app.modules.sources.models import JobSource


def register_source(
    db: Session,
    company_name: str,
    source_type: SourceType,
    identifier: str,
    *,
    enabled: bool = True,
    **company_fields,
) -> tuple[JobSource, bool]:
    """Idempotent. Returns the source and whether it was created."""
    COLLECTORS[source_type].validate(identifier)
    source = db.scalar(
        select(JobSource).where(JobSource.source_type == source_type, JobSource.identifier == identifier)
    )
    if source:
        return source, False
    company = db.scalar(select(Company).where(Company.name == company_name))
    if company is None:
        company = Company(name=company_name, **company_fields)
        db.add(company)
    source = JobSource(company=company, source_type=source_type.value, identifier=identifier, enabled=enabled)
    db.add(source)
    db.commit()
    return source, True
