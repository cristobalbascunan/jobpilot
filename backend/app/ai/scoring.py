"""Stage C. Deterministic: the same job and profile always give the same score and explanation."""

from dataclasses import dataclass

from app.ai.filters import apply_filters, place_fits
from app.catalog import get_catalog
from app.enums import FilterOutcome, Proficiency, RemoteType, SpainEligibility

VERSION = "2"  # change it when the rules below change, so that stored jobs are scored again
WEIGHTS = {"skills": 30, "experience": 25, "responsibilities": 15, "remote": 15, "salary": 10, "language": 5}
PROFICIENCY = {
    Proficiency.PROFESSIONAL: 1.0,
    Proficiency.PERSONAL: 0.7,
    Proficiency.STUDIED: 0.4,
    Proficiency.UNVERIFIED: 0.0,
}
CONFIDENCE_PENALTY = 15  # ranking points lost at zero confidence
MIN_SKILL_EVIDENCE = 3  # fewer listed skills than this cannot prove a full match


@dataclass
class Result:
    score: float
    confidence: float
    rank_score: float
    outcome: FilterOutcome
    breakdown: dict
    explanation: dict


def category_label(score: float) -> str:
    if score >= 85:
        return "Excellent match"
    if score >= 75:
        return "Strong match"
    if score >= 60:
        return "Potential match"
    return "Low priority"


def _workplace(job, preferences) -> float:
    """How sure it is that the user could take the job from where they live, the way they want to work."""
    if job.spain_eligibility == SpainEligibility.NOT_ELIGIBLE:
        return 0.0
    if job.remote_type == RemoteType.UNKNOWN and len(preferences.work_modes) < 3:
        return 0.4
    if job.remote_type != RemoteType.UNKNOWN and job.remote_type not in preferences.work_modes:
        return 0.0
    value = {SpainEligibility.CONFIRMED: 1.0, SpainEligibility.POSSIBLE: 0.7}.get(job.spain_eligibility, 0.5)
    if job.remote_type in (RemoteType.HYBRID, RemoteType.ONSITE):
        value *= {True: 1.0, None: 0.6, False: 0.0}[place_fits(job.location, preferences.places)]
    return value


def score_job(job, profile, preferences) -> Result:
    catalog = get_catalog()
    outcome, rejections, flags = apply_filters(job, profile.target_salary_min, preferences)
    have = {skill.skill.casefold(): Proficiency(skill.proficiency) for skill in profile.skills}

    matched, partial, missing = [], [], []
    got = total = 0.0
    for skill in sorted(job.skills, key=lambda item: (not item.required, item.skill)):
        if skill.skill.casefold() not in have and not catalog.counts_for(skill.skill, profile.category):
            continue
        weight = 1.0 if skill.required else 0.5
        level = have.get(skill.skill.casefold(), Proficiency.UNVERIFIED)
        total += weight
        got += weight * PROFICIENCY[level]
        entry = {"skill": skill.skill, "required": skill.required, "level": level.value}
        (
            matched
            if level is Proficiency.PROFESSIONAL
            else missing
            if level is Proficiency.UNVERIFIED
            else partial
        ).append(entry)
    padding = max(0.0, MIN_SKILL_EVIDENCE - total)  # unknown requirements count as half met
    skills = (got + 0.5 * padding) / (total + padding)

    wanted = job.extraction.get("experience_years")
    if wanted:
        experience = min(1.0, profile.years_experience / wanted)
    else:
        title = job.title.casefold()
        senior = any(word in title for word in ("staff", "principal", "head of", "lead"))
        junior = any(word in title for word in ("junior", "intern", "trainee", "graduate"))
        experience = 0.5 if senior else 0.6 if junior else 0.75

    responsibilities = job.extraction.get("category_strength", {}).get(profile.category, 0.2)

    comparable = job.salary_disclosed and job.currency == preferences.currency
    if comparable and not preferences.ignore_salary:
        top = job.salary_max or job.salary_min
        bottom = job.salary_min or job.salary_max
        salary = (
            min(1.0, top / profile.target_salary_min)
            if top < profile.target_salary_min
            else (1.0 if bottom >= profile.target_salary_min else 0.8)
        )
    else:
        salary = None  # not counted: most ads leave it out, which says nothing about the job

    other_languages = [
        name for name in job.extraction.get("languages_required", []) if name not in preferences.languages
    ]
    language = 0.0 if other_languages else 1.0

    parts = {
        "skills": skills,
        "experience": experience,
        "responsibilities": responsibilities,
        "remote": _workplace(job, preferences),
        "salary": salary,
        "language": language,
    }
    # What is not counted leaves its points to the other parts, so the best score is always 100.
    share = 100 / sum(WEIGHTS[name] for name, value in parts.items() if value is not None)
    weights = {name: 0 if value is None else WEIGHTS[name] * share for name, value in parts.items()}
    score = round(sum(weights[name] * (value or 0) for name, value in parts.items()), 1)

    confidence = 1.0
    if not comparable and not preferences.ignore_salary:
        confidence -= 0.2
    if job.spain_eligibility != SpainEligibility.CONFIRMED:
        confidence -= 0.25
    if job.remote_type == RemoteType.UNKNOWN and len(preferences.work_modes) < 3:
        confidence -= 0.2
    if job.employment_type == "UNKNOWN" and len(preferences.contracts) < 3:
        confidence -= 0.05
    if total < MIN_SKILL_EVIDENCE:
        confidence -= 0.2
    confidence = round(max(0.0, confidence), 2)

    strengths = [f"{item['skill']} used professionally" for item in matched if item["required"]][:6]
    gaps = [f"No verified experience with {item['skill']}" for item in missing if item["required"]]
    gaps += [f"{item['skill']}: {item['level'].lower()} only" for item in partial if item["required"]]
    if wanted and wanted > profile.years_experience:
        gaps.append(f"Asks for {wanted:g}+ years; this profile has {profile.years_experience:g}")
    gaps += [f"Requires {name}" for name in other_languages]
    risks = [f"Be ready to discuss {item['skill']}" for item in missing if item["required"]][:5]

    return Result(
        score=score,
        confidence=confidence,
        rank_score=round(score - (1 - confidence) * CONFIDENCE_PENALTY, 1),
        outcome=outcome,
        breakdown={
            name: {
                "weight": round(weights[name], 1),
                "value": round(value or 0, 2),
                "points": round(weights[name] * (value or 0), 1),
            }
            for name, value in parts.items()
        },
        explanation={
            "label": category_label(score),
            "rejections": rejections,
            "flags": flags,
            "matched": matched,
            "partial": partial,
            "missing": missing,
            "strengths": strengths,
            "gaps": gaps,
            "interview_risks": risks,
        },
    )
