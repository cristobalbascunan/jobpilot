import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.database import upgrade
from app.enums import ApplicationStatus


@pytest.fixture
def follow(desktop):
    """Add a job and return a function that calls the applications API."""
    client, headers = desktop
    job = {"company": "Acme", "title": "Python Developer", "description": "Python " * 10}
    job_id = client.post("/local/jobs", headers=headers, json=job).json()["id"]

    def call(method, path="", expect=200, **body):
        response = client.request(method, f"/api/v1/applications{path}", headers=headers, json=body or None)
        assert response.status_code == expect, response.text
        return response.json() if response.content else None

    call.job_id = job_id
    call.due = lambda: client.get("/local/status", headers=headers).json()["follow_ups"]
    return call


def test_from_interested_to_accepted(follow):
    one = follow("POST", expect=201, job_id=follow.job_id, notes="Nice team")
    assert one["status"] == "INTERESTED" and one["job"]["title"] == "Python Developer"
    path = f"/{one['id']}"
    for phase in ("PREPARING", "APPLIED"):
        one = follow("PATCH", path, status=phase)
    assert one["applied_at"] and one["next_step"] == "Ask for news" and one["next_followup_at"]
    one = follow("PATCH", path, step_done=True)
    assert (one["next_step"], one["next_followup_at"]) == ("", None)
    one = follow("PATCH", path, status="INTERVIEW")
    one = follow("PATCH", path, next_step="Technical interview", next_followup_at="2026-01-01T09:00:00Z")
    assert follow.due() == 1
    one = follow("PATCH", path, contact="Marta, 10:00")
    assert one["next_step"] == "Technical interview" and one["contact"] == "Marta, 10:00"
    follow("PATCH", path, status="OFFER")
    one = follow("PATCH", path, status="ACCEPTED")
    assert one["next_step"] == "" and follow.due() == 0
    kinds = [event["event_type"] for event in one["events"]]
    assert kinds == ["INTERESTED", "NOTE", "PREPARING", "APPLIED", "STEP", "INTERVIEW", "OFFER", "ACCEPTED"]


def test_applied_earlier_notes_and_undo(follow):
    path = f"/{follow('POST', expect=201, job_id=follow.job_id)['id']}"
    follow("POST", expect=409, job_id=follow.job_id)
    one = follow("PATCH", path, applied_at="2026-11-02T09:00:00Z", notes="Sent by email")
    assert one["applied_at"].startswith("2026-11-02")
    note = one["events"][-1]["id"]
    assert len(follow("DELETE", f"{path}/events/{note}")["events"]) == 1
    phase = one["events"][0]["id"]
    follow("DELETE", f"{path}/events/{phase}", expect=404)  # the history itself stays
    follow("PATCH", path, expect=422, step_done=True)
    follow("DELETE", path, expect=204)
    assert follow("GET") == []


def test_only_the_endings_are_closed():
    closed = [status for status in ApplicationStatus if status.closed]
    assert closed == ["ACCEPTED", "REJECTED", "NO_ANSWER", "WITHDRAWN"]


def test_an_older_database_gets_the_new_columns():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE applications (id INTEGER PRIMARY KEY, status VARCHAR(16))"))
        connection.execute(text("INSERT INTO applications (status) VALUES ('APPLIED')"))
        for column in ("user_id", "job_id", "created_at"):
            connection.execute(text(f"ALTER TABLE applications ADD COLUMN {column} INTEGER"))
    upgrade(engine)
    upgrade(engine)  # nothing left to do
    assert {"next_step", "contact"} <= {c["name"] for c in inspect(engine).get_columns("applications")}
    with engine.begin() as connection:
        assert connection.execute(text("SELECT next_step, contact FROM applications")).one() == ("", "")
