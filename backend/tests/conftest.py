"""Everything runs on an in-memory database and a temporary data folder, without network."""

import os
import tempfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["JOBPILOT_HOME"] = tempfile.mkdtemp(prefix="jobpilot-test-")  # never the real data
os.environ["DATA_DIR"] = os.environ["JOBPILOT_HOME"]

from app.core import config
from app.models import Base

# Tests must never pick up real keys.
os.environ["OPENAI_API_KEY"] = ""
os.environ["OPENAI_MODEL"] = ""
config.get_settings.cache_clear()


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    with sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    engine.dispose()


@pytest.fixture
def desktop(db):
    """The app as the window sees it, already set up, and the header that authorises its calls."""
    from app import desktop as module
    from app.core.database import get_db
    from tests.factories import make_user

    make_user(db)
    app = module.create_app()
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app), {"X-JobPilot-Token": module.TOKEN}
