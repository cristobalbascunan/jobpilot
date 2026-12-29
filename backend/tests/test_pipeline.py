from sqlalchemy import func, select

from app.collectors.base import CollectorError
from app.enums import SourceType
from app.models import CollectionError, Job, JobMatch, JobMatchHistory, JobSnapshot
from app.workers.discovery import run_collection
from tests.factories import make_source, make_user, raw


def fetcher(by_identifier):
    async def fetch(sources):
        return [by_identifier[source.identifier] for source in sources]

    return fetch


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_running_twice_creates_nothing_new(db):
    make_user(db)
    make_source(db)
    data = fetcher({"acme": [raw("1"), raw("2", "Senior Data Engineer")]})
    first = run_collection(db, data)
    before = (count(db, Job), count(db, JobMatch), count(db, JobMatchHistory))
    second = run_collection(db, data)
    assert first.jobs_new == 2
    assert (second.jobs_new, second.jobs_changed, second.jobs_closed) == (0, 0, 0)
    assert (count(db, Job), count(db, JobMatch), count(db, JobMatchHistory)) == before


def test_changes_are_snapshotted_and_missing_jobs_closed(db):
    make_source(db)
    run_collection(db, fetcher({"acme": [raw("1"), raw("2")]}))
    changed = raw("1", description_html="<p>Python and Docker now.</p>")
    run = run_collection(db, fetcher({"acme": [changed]}))
    assert (run.jobs_changed, run.jobs_closed) == (1, 1)
    assert count(db, JobSnapshot) == 1
    assert {job.external_id: job.status for job in db.scalars(select(Job))} == {"1": "ACTIVE", "2": "CLOSED"}
    run_collection(db, fetcher({"acme": [changed, raw("2")]}))
    assert all(job.status == "ACTIVE" for job in db.scalars(select(Job)))


def test_same_vacancy_on_two_boards_is_one(db):
    make_user(db)
    make_source(db)
    make_source(db, source_type=SourceType.LEVER, identifier="acme-lever")
    run_collection(
        db,
        fetcher(
            {
                "acme": [raw("1"), raw("2")],  # two openings on one board stay two
                "acme-lever": [raw("x", url="https://lever.test/x", locations=["Madrid"])],
            }
        ),
    )
    jobs = {job.external_id: job for job in db.scalars(select(Job))}
    assert jobs["x"].duplicate_of_id == jobs["1"].id
    assert jobs["1"].duplicate_of_id is None and jobs["2"].duplicate_of_id is None
    assert not db.scalars(select(JobMatch).where(JobMatch.job_id == jobs["x"].id)).all()


def test_one_broken_source_does_not_stop_the_run(db):
    make_source(db)
    broken = make_source(db, company="Other", identifier="other")
    run = run_collection(db, fetcher({"acme": [raw("1")], "other": CollectorError("HTTP 500")}))
    assert (run.jobs_new, run.sources_failed, count(db, CollectionError)) == (1, 1, 1)
    db.refresh(broken)
    assert broken.consecutive_failures == 1


def test_a_suddenly_empty_board_closes_nothing(db):
    make_source(db)
    run_collection(db, fetcher({"acme": [raw(str(n)) for n in range(6)]}))
    assert run_collection(db, fetcher({"acme": []})).jobs_closed == 0
