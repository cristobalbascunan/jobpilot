"""Stage B. A confirmed failure rejects; missing information only flags."""

from app.catalog import plain
from app.enums import EmploymentType, FilterOutcome, RemoteType, SpainEligibility

SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£"}
_ONLY_COUNTRY = {"", "es", "esp", "spain", "espana"}


def money(amount: int, currency: str) -> str:
    symbol = SYMBOLS.get(currency)
    return f"{symbol}{amount:,}" if symbol else f"{amount:,} {currency}"


def place_fits(location: str, places: list[str]) -> bool | None:
    """Whether the job is in one of the user's cities. None when the ad does not name a city."""
    if not places:
        return True
    text = plain(location)
    if any(plain(place).strip() in text for place in places):
        return True
    named = {part.strip() for chunk in text.split(";") for part in chunk.split(",")}
    return None if named <= _ONLY_COUNTRY else False


def apply_filters(job, floor: int, preferences) -> tuple[FilterOutcome, list[str], list[str]]:
    rejections: list[str] = []
    flags: list[str] = []

    if job.spain_eligibility == SpainEligibility.NOT_ELIGIBLE:
        rejections.append("Not open to candidates in Spain")
    elif job.spain_eligibility != SpainEligibility.CONFIRMED:
        flags.append("Spain eligibility is not confirmed")

    if job.remote_type == RemoteType.UNKNOWN:
        if len(preferences.work_modes) < 3:
            flags.append("Remote policy is not stated")
    elif job.remote_type not in preferences.work_modes:
        name = {"FULLY_REMOTE": "Fully remote", "HYBRID": "Hybrid", "ONSITE": "On-site"}[job.remote_type]
        rejections.append(f"{name} role")
    elif job.remote_type != RemoteType.FULLY_REMOTE:
        fits = place_fits(job.location, preferences.places)
        if fits is False:
            rejections.append(f"Not in {' or '.join(preferences.places)}")
        elif fits is None:
            flags.append("The city is not stated")

    if job.employment_type == EmploymentType.UNKNOWN:
        if len(preferences.contracts) < 3:
            flags.append("Contract type is not stated")
    elif job.employment_type not in preferences.contracts:
        name = {"PERMANENT": "Permanent", "FIXED_TERM": "Fixed-term", "CONTRACTOR": "Freelance"}
        rejections.append(f"{name[job.employment_type]} contract")

    if not job.salary_disclosed:
        flags.append("Salary is not disclosed")
    elif job.currency != preferences.currency:
        flags.append(f"Salary is in {job.currency or 'an unknown currency'}; not compared")
    else:
        top = job.salary_max or job.salary_min
        bottom = job.salary_min or job.salary_max
        limit = money(floor, preferences.currency)
        if top < floor:
            rejections.append(f"Salary tops out at {money(top, preferences.currency)}, below {limit}")
        elif bottom < floor:
            flags.append(f"Salary range starts below {limit}")

    if rejections:
        return FilterOutcome.REJECT, rejections, flags
    return (FilterOutcome.FLAG if flags else FilterOutcome.PASS), rejections, flags
