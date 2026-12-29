"""JobPilot as a single-user desktop app: one process, one SQLite file, no Docker, no login.

python -m app.desktop              open the window
python -m app.desktop --no-window  serve only (prints the address)
python -m app.desktop --demo       made-up data in a temporary folder; your own data is not touched
python -m app.desktop --background search once and notify (the daily task)
"""

import json
import logging
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from datetime import timedelta
from pathlib import Path

DEMO = "--demo" in sys.argv
DATA_DIR = Path(
    (tempfile.mkdtemp(prefix="jobpilot-demo-") if DEMO else os.environ.get("JOBPILOT_HOME"))
    or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "JobPilot"
)
DATA_DIR.mkdir(parents=True, exist_ok=True)
# Must be set before the settings are first read.
os.environ["DATA_DIR"] = str(DATA_DIR)
os.environ["DATABASE_URL"] = f"sqlite:///{(DATA_DIR / 'jobpilot.db').as_posix()}"
if sys.stdout is None:  # pythonw.exe has no console
    sys.stdout = sys.stderr = open(DATA_DIR / "jobpilot.log", "a", encoding="utf-8", buffering=1)

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse  # noqa: E402
from pydantic import BaseModel, Field, HttpUrl, SecretStr  # noqa: E402
from sqlalchemy import func, select, update  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402
from starlette.middleware.trustedhost import TrustedHostMiddleware  # noqa: E402

from app.api.v1 import analytics, applications, jobs, profiles, setup, sources  # noqa: E402
from app.collectors.base import CollectorError  # noqa: E402
from app.collectors.boards import InfoJobsCollector  # noqa: E402
from app.collectors.detect import detect  # noqa: E402
from app.collectors.registry import COLLECTORS  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import get_db, get_sessionmaker, upgrade, utcnow  # noqa: E402
from app.core.logging import setup_logging  # noqa: E402
from app.core.security import current_user  # noqa: E402
from app.enums import ApplicationStatus, FilterOutcome, SourceType  # noqa: E402
from app.local import (  # noqa: E402
    SECRETS,
    LocalSettings,
    daily_task_enabled,
    notify,
    save_secret,
    set_daily_task,
    single_collection,
    suggest_cv,
)
from app.models import Application, CollectionRun, Job, JobMatch, JobProfile, User  # noqa: E402
from app.modules.documents.letter import language_of  # noqa: E402
from app.modules.jobs.ingest import add_manual_job, mark_duplicates, reread_stored_jobs  # noqa: E402
from app.modules.matching.service import match_all, match_job  # noqa: E402
from app.modules.sources.service import register_source  # noqa: E402
from app.workers.discovery import PROGRESS, run_collection  # noqa: E402

log = logging.getLogger("jobpilot")
ROOT = Path(__file__).resolve().parent
TOKEN = secrets.token_urlsafe(32)
STALE_AFTER = timedelta(hours=12)
STRONG = 75
LOCAL = LocalSettings(DATA_DIR)
_collecting = threading.Lock()


def prepare() -> None:
    """Create the database, the one local user and the starting list of companies."""
    session_factory = get_sessionmaker()
    upgrade(session_factory.kw["bind"])
    with session_factory() as db:
        # "Saved" and "Interested" used to be two phases.
        db.execute(update(Application).where(Application.status == "SAVED").values(status="INTERESTED"))
        user = db.scalar(select(User))
        if user is None:
            user = User(email="me@localhost.local")
            db.add(user)
            db.commit()
        listed = ROOT.parent / "sources.json"
        for entry in json.loads(listed.read_text(encoding="utf-8")):
            register_source(
                db,
                entry["company"],
                SourceType(entry["type"]),
                entry["identifier"],
                enabled=entry.get("enabled", True),
                country=entry.get("country"),
            )

        if reread_stored_jobs(db):  # the roles or skills changed since the last start
            match_all(db)
        db.commit()


def is_set_up() -> bool:
    with get_sessionmaker()() as db:
        return db.scalar(select(JobProfile.id).limit(1)) is not None


def collect() -> dict | None:
    """Search every source. None when another JobPilot process is already doing it."""
    with single_collection(DATA_DIR) as allowed:
        if not allowed:
            return None
        started = utcnow()
        with get_sessionmaker()() as db:
            run = run_collection(db)
            strong = db.scalar(
                select(func.count(func.distinct(Job.id)))
                .join(JobMatch, JobMatch.job_id == Job.id)
                .where(
                    Job.first_seen_at >= started,
                    Job.duplicate_of_id.is_(None),
                    JobMatch.score >= STRONG,
                    JobMatch.outcome != FilterOutcome.REJECT,
                )
            )
            return {"new": run.jobs_new, "strong": strong}


def refresh_in_background() -> bool:
    """Start a collection unless one is already running."""
    if not _collecting.acquire(blocking=False):
        return False

    def work():
        try:
            collect()
        except Exception:
            log.exception("collection failed")
        finally:
            _collecting.release()

    threading.Thread(target=work, daemon=True).start()
    return True


def back_up() -> None:
    """One copy of the database a day, the last seven kept."""
    folder = DATA_DIR / "backups"
    folder.mkdir(exist_ok=True)
    source, target = DATA_DIR / "jobpilot.db", folder / f"jobpilot-{utcnow():%Y-%m-%d}.db"
    if source.exists() and not target.exists():
        with closing(sqlite3.connect(source)) as current, closing(sqlite3.connect(target)) as copy:
            current.backup(copy)
        for old in sorted(folder.glob("jobpilot-????-??-??.db"))[:-7]:
            old.unlink()


class ManualJob(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=3, max_length=500)
    url: HttpUrl | None = None
    location: str = Field("", max_length=300)
    description: str = Field(min_length=30, max_length=100_000)


class NewCompany(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    url: HttpUrl


class SettingsIn(BaseModel):
    """Only the fields that are sent change. An empty secret removes it."""

    cv_folder: str | None = Field(None, max_length=500)
    openai_model: str | None = Field(None, max_length=100)
    openai_api_key: SecretStr | None = None
    infojobs_client_id: SecretStr | None = None
    infojobs_client_secret: SecretStr | None = None
    daily_search: bool | None = None


class CvName(BaseModel):
    name: str


async def _with_client(work):
    headers = {"User-Agent": get_settings().user_agent}
    async with httpx.AsyncClient(timeout=30, headers=headers) as client:
        return await work(client)


def _settings_out() -> dict:
    settings = get_settings()
    return {
        "cv_folder": LOCAL.read()["cv_folder"],
        "cvs": [path.name for path in LOCAL.cvs()],
        "openai_model": settings.openai_model,
        "openai_key_saved": bool(settings.openai_api_key),
        "infojobs_saved": bool(settings.infojobs_client_id and settings.infojobs_client_secret),
        "daily_search": daily_task_enabled(),
    }


def create_app() -> FastAPI:
    app = FastAPI(title="JobPilot", docs_url=None, redoc_url=None, openapi_url=None)
    for module in (setup, jobs, profiles, sources, applications, analytics):
        app.include_router(module.router, prefix="/api/v1")

    def local_user(db: Session = Depends(get_db)) -> User:
        return db.scalar(select(User))

    app.dependency_overrides[current_user] = local_user

    # Web pages in your browser can reach 127.0.0.1 too, so every call needs the per-launch token.
    @app.middleware("http")
    async def require_token(request: Request, call_next):
        if request.url.path != "/" and request.headers.get("x-jobpilot-token") != TOKEN:
            return JSONResponse({"detail": "Forbidden"}, status_code=403)
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.get("/", response_class=HTMLResponse)
    def index():
        page = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        return page.replace("__TOKEN__", TOKEN)

    @app.get("/local/status")
    def status(db: Session = Depends(get_db)):
        run = db.scalar(
            select(CollectionRun)
            .where(CollectionRun.finished_at.is_not(None))
            .order_by(CollectionRun.id.desc())
        )
        return {
            "set_up": db.scalar(select(JobProfile.id).limit(1)) is not None,
            "demo": DEMO,
            "collecting": _collecting.locked(),
            "progress": PROGRESS,
            "last_run": run.finished_at if run else None,
            "new": run.jobs_new if run else 0,
            "failed": run.sources_failed if run else 0,
            "follow_ups": db.scalar(
                select(func.count(Application.id)).where(
                    Application.next_followup_at <= utcnow(),
                    Application.status.in_([s for s in ApplicationStatus if not s.closed]),
                )
            ),
        }

    @app.post("/local/companies", status_code=201)
    async def add_company(body: NewCompany, db: Session = Depends(get_db)):
        """Work out the hiring system from the address and check it answers before saving it."""
        try:
            found = await _with_client(lambda client: detect(str(body.url), client))
        except httpx.HTTPError:
            raise HTTPException(422, "That page could not be opened") from None
        if found is None:
            raise HTTPException(422, "JobPilot cannot read that site. Paste its jobs in Add a job instead")
        source_type, identifier = found
        try:
            COLLECTORS[source_type].validate(identifier)
            jobs_found = await _with_client(lambda client: COLLECTORS[source_type](client).fetch(identifier))
        except CollectorError:
            raise HTTPException(422, f"It looks like {source_type.title()}, but it gave no jobs") from None
        source, created = register_source(db, body.company.strip(), source_type, identifier)
        return {
            "company": source.company.name,
            "system": source_type,
            "jobs": len(jobs_found),
            "new": created,
        }

    @app.get("/local/settings")
    def read_settings():
        return _settings_out()

    @app.put("/local/settings")
    async def write_settings(body: SettingsIn, db: Session = Depends(get_db)):
        if body.cv_folder is not None:
            if body.cv_folder and not Path(body.cv_folder).is_dir():
                raise HTTPException(422, "That CV folder does not exist")
            LOCAL.write(cv_folder=body.cv_folder)
        if body.openai_model is not None:
            LOCAL.write(openai_model=body.openai_model.strip())
        for name in SECRETS:
            value = getattr(body, name)
            if value is not None:
                save_secret(name, value.get_secret_value().strip())
        LOCAL.apply()
        if body.infojobs_client_id is not None or body.infojobs_client_secret is not None:
            await _switch_infojobs(db)
        if body.daily_search is not None:
            try:
                await run_in_threadpool(set_daily_task, body.daily_search)
            except RuntimeError as error:
                raise HTTPException(500, str(error)) from None
        return await run_in_threadpool(_settings_out)

    async def _switch_infojobs(db: Session) -> None:
        settings = get_settings()
        source, _ = register_source(db, "InfoJobs", SourceType.INFOJOBS, "spain")
        source.enabled = False
        db.commit()
        if not (settings.infojobs_client_id and settings.infojobs_client_secret):
            return

        async def check(client):
            collector = InfoJobsCollector(client)
            await collector.get_json(
                InfoJobsCollector.LIST, {"q": "python", "maxResults": 1}, auth=collector.auth()
            )

        try:
            await _with_client(check)
        except CollectorError as error:
            raise HTTPException(422, f"Saved, but InfoJobs did not accept them: {error}") from None
        source.enabled = True
        db.commit()

    @app.get("/local/cv/{job_id}")
    def cv_for(job_id: int, db: Session = Depends(get_db)):
        job = db.get(Job, job_id)
        if job is None:
            raise HTTPException(404, "Job not found")
        strength = job.extraction.get("category_strength", {})
        category = max(strength, key=strength.get, default="")
        cvs = LOCAL.cvs()
        best = suggest_cv(cvs, category, language_of(job.description))
        return {"suggested": best.name if best else None, "all": [path.name for path in cvs]}

    @app.post("/local/cv/show")
    def show_cv(body: CvName):
        """Show the file in Explorer, ready to drag into an application form."""
        path = next((path for path in LOCAL.cvs() if path.name == body.name), None)
        if path is None:
            raise HTTPException(404, "CV not found")
        subprocess.Popen(["explorer.exe", "/select,", str(path)])
        return {"ok": True}

    @app.post("/local/refresh")
    def refresh():
        if DEMO:
            raise HTTPException(409, "This is the demo. Start JobPilot without --demo to search")
        if not is_set_up():
            raise HTTPException(409, "Choose your roles first")
        return {"started": refresh_in_background()}

    @app.post("/local/jobs", status_code=201)
    def paste(body: ManualJob, db: Session = Depends(get_db)):
        job = add_manual_job(
            db,
            company_name=body.company.strip(),
            title=body.title.strip(),
            url=str(body.url or ""),
            location=body.location.strip(),
            description=body.description,
        )
        mark_duplicates(db)
        match_job(db, job, list(db.scalars(select(JobProfile))))
        db.commit()
        return {"id": job.id}

    return app


def _stale() -> bool:
    with get_sessionmaker()() as db:
        last = db.scalar(
            select(CollectionRun.finished_at)
            .where(CollectionRun.finished_at.is_not(None))
            .order_by(CollectionRun.id.desc())
        )
    return last is None or utcnow() - last > STALE_AFTER


def start() -> None:
    """Everything that has to be ready before the first screen."""
    LOCAL.apply()
    back_up()
    prepare()
    if DEMO:
        from app.demo import fill

        fill()


def main() -> None:
    setup_logging()
    if "--background" in sys.argv:
        start()
        found = collect() if is_set_up() else None
        if found and found["strong"]:
            count = found["strong"]
            notify(
                "JobPilot", f"{count} new strong match{'es' if count > 1 else ''}. Open JobPilot to see them."
            )
        return
    if "--no-window" in sys.argv:
        address, thread = serve()
        print(address, flush=True)
        thread.join()
        return
    import webview

    # The window opens at once and waits there: starting can take a while after an update.
    splash = (ROOT / "ui" / "splash.html").read_text(encoding="utf-8")
    window = webview.create_window(
        "JobPilot", html=splash, width=1280, height=850, min_size=(900, 600), text_select=True
    )

    def open_app():
        window.events.loaded.wait(10)  # a page loaded before this one is ready would be lost
        try:
            window.load_url(serve()[0])
        except Exception:
            log.exception("could not start")
            where = DATA_DIR / "jobpilot.log"
            window.load_html(splash.replace("Opening JobPilot…", f"JobPilot could not start. See {where}"))

    webview.start(open_app)


def serve() -> tuple[str, threading.Thread]:
    """Start the app on a free port of this computer."""
    start()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise RuntimeError("the local server stopped")
        time.sleep(0.05)
    if not DEMO and is_set_up() and _stale():
        refresh_in_background()

    return f"http://127.0.0.1:{port}/", thread


if __name__ == "__main__":
    main()
