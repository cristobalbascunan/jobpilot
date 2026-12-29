import pytest

from app.ai import llm
from app.ai.extraction import extract, salary_from_text
from app.enums import EmploymentType, RemoteType, SpainEligibility
from tests.factories import raw


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Salary: €40,000 - €50,000 per year", (40000, 50000)),
        ("Banda salarial 36.000 – 42.000 €", (36000, 42000)),
        ("We pay 40-50k EUR", (40000, 50000)),
        ("€45k to €55k", (45000, 55000)),
        ("Germany: €70k - €80k\nSpain: €40k - €48k", (40000, 48000)),
        ("Germany: €70k - €80k\nFrance: €60k - €65k", None),  # ambiguous
        ("We serve 40,000 - 50,000 customers", None),  # no currency
        ("$100,000 - $120,000", None),
        ("Customers of typically €20K–€100K ARR", None),
    ],
)
def test_salary_from_text(text, expected):
    assert salary_from_text(text) == expected


def test_missing_information_stays_unknown():
    data = extract(
        raw(
            description_html="<p>Join us.</p>",
            locations=[],
            remote_hint=RemoteType.UNKNOWN,
            salary_min=None,
            salary_max=None,
            currency=None,
        )
    )
    assert data.remote_type is RemoteType.UNKNOWN
    assert data.employment_type is EmploymentType.UNKNOWN
    assert data.spain_eligibility is SpainEligibility.UNKNOWN
    assert data.salary_min is None and data.salary_max is None


@pytest.mark.parametrize(
    "location,expected",
    [
        ("Remote - Spain", SpainEligibility.CONFIRMED),
        ("Remote, EMEA", SpainEligibility.POSSIBLE),
        ("Remote - US", SpainEligibility.NOT_ELIGIBLE),
        ("Remote", SpainEligibility.UNKNOWN),
        ("Home based - EMEA", SpainEligibility.POSSIBLE),
    ],
)
def test_spain_eligibility(location, expected):
    data = extract(raw(locations=[location], description_html="<p>Tell us about yourself.</p>"))
    assert data.spain_eligibility is expected


def test_home_based_means_remote():
    data = extract(raw(locations=["Home based - EMEA"], remote_hint=RemoteType.UNKNOWN))
    assert data.remote_type is RemoteType.FULLY_REMOTE


def test_required_and_preferred_skills():
    data = extract(raw())
    assert data.skills["Python"] and data.skills["FastAPI"] and data.skills["PostgreSQL"]
    assert data.skills["Airflow"] is False
    assert data.experience_years == 4


def test_llm_values_need_a_verbatim_quote():
    rules = extract(
        raw(
            description_html="<p>Python role. Contrato estable.</p>",
            salary_min=None,
            salary_max=None,
            currency=None,
        )
    )
    answer = llm.LLMExtraction(
        required_skills=["Python", "Kubernetes"],
        preferred_skills=[],
        experience_years=9,
        experience_evidence="at least 9 years",
        salary_min_eur_per_year=90000,
        salary_max_eur_per_year=99000,
        salary_evidence="90k to 99k",
        remote_type=RemoteType.HYBRID,
        remote_evidence=None,
        employment_type=EmploymentType.PERMANENT,
        employment_evidence="Contrato  estable",
        spain_eligibility=SpainEligibility.UNKNOWN,
        spain_evidence=None,
        languages_required=[],
    )
    merged, evidence = llm.merge(rules, answer, "Python Backend Engineer")
    assert merged.employment_type is EmploymentType.PERMANENT  # quoted
    assert merged.salary_min is None and merged.experience_years is None  # invented quotes
    assert "Kubernetes" not in merged.skills  # not in the posting
    assert merged.remote_type is RemoteType.FULLY_REMOTE  # structured data wins
    assert set(evidence) == {"employment"}
