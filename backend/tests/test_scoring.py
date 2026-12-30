from types import SimpleNamespace

import pytest

from app.ai.filters import apply_filters
from app.ai.scoring import score_job
from app.enums import FilterOutcome

KNOWN = ["Python", "FastAPI", "SQL"]


def job(**changes):
    fields = dict(
        title="Python Backend Engineer",
        location="Madrid, Spain",
        spain_eligibility="CONFIRMED",
        remote_type="FULLY_REMOTE",
        employment_type="PERMANENT",
        salary_disclosed=True,
        salary_min=36000,
        salary_max=42000,
        currency="EUR",
        skills=[SimpleNamespace(skill=name, required=True) for name in KNOWN],
        extraction={"experience_years": 4, "category_strength": {"BACKEND_PYTHON": 1.0}},
    )
    return SimpleNamespace(**(fields | changes))


PREFERENCES = SimpleNamespace(
    work_modes=["FULLY_REMOTE"],
    contracts=["PERMANENT"],
    places=[],
    languages=["English", "Spanish"],
    currency="EUR",
    ignore_salary=False,
)

PROFILE = SimpleNamespace(
    category="BACKEND_PYTHON",
    years_experience=6,
    target_salary_min=35000,
    skills=[SimpleNamespace(skill=name, proficiency="PROFESSIONAL") for name in KNOWN],
)


def test_full_match_scores_100():
    result = score_job(job(), PROFILE, PREFERENCES)
    assert (result.score, result.confidence, result.outcome) == (100, 1.0, FilterOutcome.PASS)


@pytest.mark.parametrize(
    "changes",
    [
        {"spain_eligibility": "NOT_ELIGIBLE"},
        {"remote_type": "HYBRID"},
        {"remote_type": "ONSITE"},
        {"employment_type": "CONTRACTOR"},
        {"salary_min": 28000, "salary_max": 32000},
    ],
)
def test_confirmed_failures_reject(changes):
    assert apply_filters(job(**changes), 35000, PREFERENCES)[0] is FilterOutcome.REJECT


@pytest.mark.parametrize(
    "changes",
    [
        {"spain_eligibility": "UNKNOWN"},
        {"remote_type": "UNKNOWN"},
        {"employment_type": "UNKNOWN"},
        {"salary_disclosed": False, "salary_min": None, "salary_max": None, "currency": None},
        {"currency": "USD"},
        {"salary_min": 30000, "salary_max": 40000},
    ],
)
def test_missing_information_only_flags(changes):
    assert apply_filters(job(**changes), 35000, PREFERENCES)[0] is FilterOutcome.FLAG


def test_uncertain_job_ranks_below_confirmed_one():
    uncertain = score_job(
        job(
            salary_disclosed=False,
            salary_min=None,
            salary_max=None,
            currency=None,
            spain_eligibility="POSSIBLE",
        ),
        PROFILE,
        PREFERENCES,
    )
    confirmed = score_job(
        job(extraction={"experience_years": 10, "category_strength": {"BACKEND_PYTHON": 1.0}}),
        PROFILE,
        PREFERENCES,
    )
    assert uncertain.score > 80 and confirmed.score < 92
    assert confirmed.rank_score > uncertain.rank_score


def test_a_single_listed_skill_cannot_be_a_full_match():
    result = score_job(job(skills=[SimpleNamespace(skill="Python", required=True)]), PROFILE, PREFERENCES)
    assert result.breakdown["skills"]["value"] == 0.67
    assert result.confidence == 0.8


def test_gaps_are_explained():
    result = score_job(job(skills=[SimpleNamespace(skill="Airflow", required=True)]), PROFILE, PREFERENCES)
    assert "No verified experience with Airflow" in result.explanation["gaps"]
    assert result.breakdown["skills"]["value"] == 0.33


def prefer(**changes):
    return SimpleNamespace(**(vars(PREFERENCES) | changes))


def test_hybrid_work_is_accepted_only_in_the_chosen_cities():
    hybrid = prefer(work_modes=["FULLY_REMOTE", "HYBRID"], places=["Málaga"])

    def outcome(location):
        return apply_filters(job(remote_type="HYBRID", location=location), 35000, hybrid)

    assert outcome("Malaga, Spain")[0] is FilterOutcome.PASS
    assert outcome("Madrid, Spain")[1] == ["Not in Málaga"]
    assert outcome("Spain; ES")[2] == ["The city is not stated"]
    assert score_job(job(remote_type="HYBRID", location="Malaga"), PROFILE, hybrid).score == 100
    assert outcome("Madrid")[0] is FilterOutcome.REJECT


def test_contract_currency_and_languages_follow_the_preferences():
    freelance = prefer(contracts=["CONTRACTOR"], currency="USD", languages=["Spanish"])
    offer = job(employment_type="CONTRACTOR", currency="USD")
    offer.extraction["languages_required"] = ["English"]
    result = score_job(offer, PROFILE, freelance)
    assert result.outcome is FilterOutcome.PASS and "Requires English" in result.explanation["gaps"]
    assert apply_filters(job(), 35000, freelance)[1] == ["Permanent contract"]
    assert "not compared" in apply_filters(job(employment_type="CONTRACTOR"), 35000, freelance)[2][0]


def test_skills_of_other_professions_do_not_count_as_gaps():
    offer = job(
        skills=[SimpleNamespace(skill=name, required=True) for name in ("Python", "Excel", "Airflow")]
    )
    assert score_job(offer, PROFILE, PREFERENCES).explanation["gaps"] == [
        "No verified experience with Airflow"
    ]
    accountant = SimpleNamespace(**(vars(PROFILE) | {"category": "FINANCE"}))
    gaps = score_job(offer, accountant, PREFERENCES).explanation["gaps"]
    assert gaps == ["No verified experience with Excel"]


HIDDEN = {"salary_disclosed": False, "salary_min": None, "salary_max": None, "currency": None}


def test_a_hidden_salary_costs_no_points():
    result = score_job(job(**HIDDEN), PROFILE, PREFERENCES)
    assert result.score == 100
    assert result.breakdown["salary"] == {"weight": 0, "value": 0, "points": 0}
    assert sum(part["weight"] for part in result.breakdown.values()) == pytest.approx(100, abs=0.3)
    assert "Salary is not disclosed" in result.explanation["flags"]


def test_salary_can_be_left_out_of_the_score():
    ignore = prefer(ignore_salary=True)
    partly_below = job(salary_min=30000, salary_max=40000)
    assert score_job(partly_below, PROFILE, PREFERENCES).score == 98
    assert score_job(partly_below, PROFILE, ignore).score == 100
    assert (
        score_job(job(**HIDDEN), PROFILE, ignore).rank_score == score_job(job(), PROFILE, ignore).rank_score
    )
    too_low = job(salary_min=28000, salary_max=32000)
    assert score_job(too_low, PROFILE, ignore).outcome is FilterOutcome.REJECT
