from types import SimpleNamespace

from app.collectors.base import RawJob
from app.enums import RemoteType, SourceType
from app.models import User
from app.modules.profiles.service import new_profile
from app.modules.sources.service import register_source

DESCRIPTION = """<h3>Requirements</h3><ul>
<li>4+ years of experience with Python</li><li>FastAPI and PostgreSQL</li></ul>
<h3>Nice to have</h3><ul><li>Airflow</li></ul>
<p>This is a permanent contract.</p>"""


def raw(external_id="1", title="Python Backend Engineer", **changes) -> RawJob:
    fields = {
        "external_id": external_id,
        "title": title,
        "url": f"https://example.test/jobs/{external_id}",
        "description_html": DESCRIPTION,
        "locations": ["Madrid, Spain"],
        "remote_hint": RemoteType.FULLY_REMOTE,
        "salary_min": 36000,
        "salary_max": 42000,
        "currency": "EUR",
    }
    return RawJob(**(fields | changes))


def make_source(db, company="Acme", source_type=SourceType.GREENHOUSE, identifier="acme"):
    return register_source(db, company, source_type, identifier)[0]


ROLES = ("BACKEND_PYTHON", "DATA_ENGINEERING", "AI_LLM", "FULL_STACK_PYTHON", "DATA_ANALYTICS")


def make_user(db, roles=ROLES, skills=("Python", "FastAPI", "SQL", "PostgreSQL")):
    account = User(email="me@localhost.local")
    db.add(account)
    db.flush()
    known = [SimpleNamespace(skill=name, proficiency="PROFESSIONAL", evidence="") for name in skills]
    for role in roles:
        db.add(new_profile(account.id, role, 6, (35000, 40000), known))
    db.commit()
    return account
