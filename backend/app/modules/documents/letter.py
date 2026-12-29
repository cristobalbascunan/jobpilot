"""A cover letter draft made of the user's own paragraphs. No model writes it, so it cannot invent anything."""

import re

from app.catalog import get_catalog
from app.enums import Proficiency

TEXT = {
    "es": {
        "hello": "Hola:",
        "open": "Me interesa el puesto de {title} en {company}.",
        "skills": " Encaja con lo que he hecho hasta ahora, en especial con {skills}.",
        "about": "[Escribe aquí dos o tres frases sobre tu experiencia. Guárdalas en Profile > Cover letter y "
        "aparecerán en todas tus cartas.]",
        "gap": "No he trabajado con {gaps}, y prefiero decirlo desde el principio.",
        "close": "Me encantará contaros más.",
        "bye": "Un saludo,",
        "and": "y",
        "or": "ni",
    },
    "en": {
        "hello": "Hello,",
        "open": "I'm interested in the {title} position at {company}.",
        "skills": " It fits the work I've done so far, especially with {skills}.",
        "about": "[Write two or three sentences about your experience here. Save them in Profile > Cover letter "
        "and they will appear in all your letters.]",
        "gap": "I haven't worked with {gaps}, and I'd rather say so from the start.",
        "close": "I'd be glad to tell you more.",
        "bye": "Kind regards,",
        "and": "and",
        "or": "or",
    },
}


def language_of(text: str) -> str:
    words = re.findall(r"[a-záéíóúñ]+", text.lower())
    spanish = sum(word in {"de", "la", "que", "en", "los", "para", "con", "una", "y"} for word in words)
    english = sum(word in {"the", "and", "of", "to", "with", "you", "our", "for", "in"} for word in words)
    return "es" if spanish > english else "en"


def _join(items: list[str], word: str) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {word} {items[-1]}"


def draft(job, profile, preferences, language: str) -> str:
    text = TEXT[language]
    own = (preferences.letters or {}).get(language, {})
    levels = {skill.skill.casefold(): skill.proficiency for skill in profile.skills}
    required = [skill.skill for skill in job.skills if skill.required]
    strong = [s for s in required if levels.get(s.casefold()) == Proficiency.PROFESSIONAL][:4]
    gaps = [
        s
        for s in required
        if levels.get(s.casefold(), "UNVERIFIED") == Proficiency.UNVERIFIED
        and get_catalog().counts_for(s, profile.category)
    ][:2]

    opening = text["open"].format(title=job.title, company=job.company.name)
    if strong:
        opening += text["skills"].format(skills=_join(strong, text["and"]))
    about = own.get("roles", {}).get(profile.category) or own.get("about") or text["about"]
    parts = [text["hello"], opening, about.strip()]
    if gaps:
        parts.append(text["gap"].format(gaps=_join(gaps, text["or"])))
    parts.append((own.get("closing") or text["close"]).strip())
    parts.append(f"{text['bye']}\n{preferences.full_name}".strip())
    return "\n\n".join(parts)
