"""Made-up jobs for a made-up person, to try JobPilot or take screenshots. Every company here is fictional."""

from datetime import timedelta
from types import SimpleNamespace

from sqlalchemy import select

from app.collectors.base import RawJob
from app.core.database import get_sessionmaker, utcnow
from app.enums import EmploymentType, RemoteType, SourceType
from app.models import Application, ApplicationEvent, CollectionRun, Job, User
from app.modules.jobs.ingest import ingest_source
from app.modules.matching.service import match_all
from app.modules.preferences.service import get_preferences
from app.modules.profiles.service import new_profile
from app.modules.sources.service import register_source

SKILLS = {
    "PROFESSIONAL": [
        "JavaScript",
        "TypeScript",
        "React",
        "HTML",
        "CSS",
        "Figma",
        "Accessibility",
        "REST APIs",
    ],
    "PERSONAL": ["Next.js", "Cypress"],
    "STUDIED": ["Node.js"],
}
ABOUT = {
    "es": "Llevo cinco años creando interfaces accesibles con React, desde el diseño hasta producción.",
    "en": "For five years I've built accessible interfaces with React, from design to production.",
}
REMOTE, HYBRID, UNKNOWN = RemoteType.FULLY_REMOTE, RemoteType.HYBRID, RemoteType.UNKNOWN
# (company, title, place, work mode, salary, contract, must have, nice to have)
JOBS = [
    ("Faro Azul", "Senior Frontend Developer (React)", "Remote - Spain", REMOTE, (38000, 45000), "permanent",
     "4 years of experience with React and TypeScript. HTML and CSS. Accessibility", "Next.js. Cypress"),
    ("Nube Norte", "Desarrollador/a Frontend", "Valencia, Spain", REMOTE, (34000, 40000), "permanent",
     "3 años de experiencia con JavaScript, React y REST APIs", "Figma"),
    ("Lince Software", "Frontend Engineer, Design Systems", "Remote, Europe", REMOTE, None, "permanent",
     "5 years of experience with TypeScript, React and CSS. Accessibility", "Figma. Playwright"),
    ("Taller Orbital", "React Developer", "Madrid, Spain", UNKNOWN, (36000, 42000), "",
     "React, TypeScript and GraphQL. 3 years of experience", "Docker"),
    ("Mareas Digital", "Product Designer", "Remote - Spain", REMOTE, (35000, 41000), "permanent",
     "Figma, Prototyping and Design Systems. 3 years of experience", "User Research. HTML and CSS"),
    ("Cobalto Labs", "UX/UI Designer", "Spain", REMOTE, None, "permanent",
     "Figma. Usability Testing. Fluent English", "Motion Design"),
    ("Puerto Pixel", "Frontend Developer - Angular", "Bilbao, Spain", REMOTE, (33000, 38000), "permanent",
     "Angular and TypeScript. 4 years of experience", "Cypress"),
    ("Sierra Cloud", "Senior React Engineer", "Barcelona, Spain", HYBRID, (45000, 52000), "permanent",
     "React and TypeScript. 5 years of experience", "Node.js"),
    ("Brisa Commerce", "Frontend Developer", "Sevilla, Spain", REMOTE, (24000, 28000), "permanent",
     "JavaScript, HTML and CSS", "Vue"),
]  # fmt: skip

# (job, phases so far, days since the start, next step, due in days, contact, history)
FOLLOWED = [
    (1, ["INTERESTED", "APPLIED"], 9, "Ask for news", -2, "", []),
    (2, ["INTERESTED", "PREPARING"], 2, "Finish the portfolio", 1, "", [("NOTE", "Ask about the team size")]),
    (
        4,
        ["INTERESTED", "PREPARING", "APPLIED", "INTERVIEW"],
        14,
        "Portfolio review",
        3,
        "Marta (recruiter)",
        [("STEP", "First call with HR"), ("NOTE", "Team of 5. They use Figma and React")],
    ),
]


def fill() -> None:
    with get_sessionmaker()() as db:
        user = db.scalar(select(User))
        preferences = get_preferences(db)
        preferences.full_name = "Alex Demo"
        preferences.letters = {
            language: {"about": about, "closing": "", "roles": {}} for language, about in ABOUT.items()
        }
        skills = [
            SimpleNamespace(skill=name, proficiency=level, evidence="")
            for level, names in SKILLS.items()
            for name in names
        ]
        db.add(new_profile(user.id, "FRONTEND", 5, (32000, 40000), skills))
        db.add(new_profile(user.id, "PRODUCT_DESIGNER", 2, (32000, 40000), skills))
        db.flush()
        for number, (company, title, place, mode, pay, contract, needs, extras) in enumerate(JOBS):
            source, _ = register_source(db, company, SourceType.GREENHOUSE, f"demo-{number}", enabled=False)
            text = f"<h3>About the role</h3><p>{title} at {company}. This job ad is made up.</p>"
            text += f"<h3>Requirements</h3><p>{needs}.</p><h3>Nice to have</h3><p>{extras}.</p>"
            raw = RawJob(
                external_id=str(number),
                title=title,
                url=f"https://example.com/jobs/{number}",
                description_html=text,
                locations=[place],
                remote_hint=mode,
                employment_hint=EmploymentType.PERMANENT if contract else EmploymentType.UNKNOWN,
                salary_min=pay and pay[0],
                salary_max=pay and pay[1],
                currency=pay and "EUR",
            )
            ingest_source(db, source, [raw])
        db.add(
            CollectionRun(
                finished_at=utcnow(), sources_total=len(JOBS), jobs_seen=len(JOBS), jobs_new=len(JOBS)
            )
        )
        match_all(db)
        jobs = list(db.scalars(select(Job).order_by(Job.id)))
        for number, phases, days, step, due, contact, notes in FOLLOWED:
            events = [ApplicationEvent(event_type=phase, notes="") for phase in phases]
            events += [ApplicationEvent(event_type=kind, notes=text) for kind, text in notes]
            for position, event in enumerate(events):
                event.created_at = utcnow() - timedelta(days=days - position * days / len(events))
            db.add(
                Application(
                    user_id=user.id,
                    job_id=jobs[number].id,
                    status=phases[-1],
                    applied_at=utcnow() - timedelta(days=days) if "APPLIED" in phases else None,
                    next_step=step,
                    next_followup_at=utcnow() + timedelta(days=due),
                    contact=contact,
                    events=events,
                )
            )
        db.commit()
