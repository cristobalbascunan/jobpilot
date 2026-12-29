"""The daily pipeline: fetch every enabled source concurrently, persist one by one, then match."""

import asyncio
import logging
from functools import partial

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog import Scope
from app.collectors.base import RawJob
from app.collectors.registry import COLLECTORS
from app.core.config import get_settings
from app.core.database import utcnow
from app.modules.jobs.ingest import ingest_source, mark_duplicates
from app.modules.matching.service import match_all
from app.modules.preferences.service import load_context
from app.modules.sources.models import CollectionError, CollectionRun, JobSource

log = logging.getLogger(__name__)

PER_HOST_CONCURRENCY = 2
PAUSE_SECONDS = 0.5
# Where the search running in this process is, for the progress bar.
PROGRESS = {"step": "", "done": 0, "total": 0}


async def fetch_all(sources: list[JobSource], scope: Scope) -> list[list[RawJob] | Exception]:
    gates = {source_type: asyncio.Semaphore(PER_HOST_CONCURRENCY) for source_type in COLLECTORS}
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": get_settings().user_agent}) as client:

        async def fetch(source: JobSource):
            async with gates[source.source_type]:
                try:
                    return await COLLECTORS[source.source_type](client, scope=scope).fetch(source.identifier)
                except Exception as error:  # one broken source must not stop the run
                    return error
                finally:
                    PROGRESS["done"] += 1
                    await asyncio.sleep(PAUSE_SECONDS)

        return await asyncio.gather(*(fetch(source) for source in sources))


def run_collection(db: Session, fetcher=None) -> CollectionRun:
    fetcher = fetcher or partial(fetch_all, scope=load_context(db).scope())
    sources = list(db.scalars(select(JobSource).where(JobSource.enabled).order_by(JobSource.id)))
    run = CollectionRun(
        sources_total=len(sources), sources_failed=0, jobs_seen=0, jobs_new=0, jobs_changed=0, jobs_closed=0
    )
    db.add(run)
    db.commit()

    PROGRESS.update(step="reading", done=0, total=len(sources))
    results = asyncio.run(fetcher(sources)) if sources else []
    PROGRESS.update(step="saving", done=0)
    for source, result in zip(sources, results, strict=True):
        source_id = source.id
        try:
            if isinstance(result, Exception):
                raise result
            stats = ingest_source(db, source, result, COLLECTORS[source.source_type].complete)
            source.last_checked_at = source.last_success_at = utcnow()
            source.consecutive_failures = 0
            run.jobs_seen += stats.seen
            run.jobs_new += stats.new
            run.jobs_changed += stats.changed
            run.jobs_closed += stats.closed
            db.commit()
        except Exception as error:
            db.rollback()
            log.error("source %s failed: %s", source_id, error)
            source = db.get(JobSource, source_id)
            source.last_checked_at = utcnow()
            source.consecutive_failures += 1
            run.sources_failed += 1
            db.add(CollectionError(run_id=run.id, source_id=source_id, message=str(error)[:2000]))
            db.commit()
        PROGRESS["done"] += 1

    PROGRESS.update(step="scoring")
    mark_duplicates(db)
    match_all(db)
    run.finished_at = utcnow()
    db.commit()
    log.info(
        "run %s: %d seen, %d new, %d changed, %d closed, %d/%d sources failed",
        run.id,
        run.jobs_seen,
        run.jobs_new,
        run.jobs_changed,
        run.jobs_closed,
        run.sources_failed,
        run.sources_total,
    )
    return run
