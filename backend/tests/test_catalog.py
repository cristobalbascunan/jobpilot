"""The role and skill files. Add a line here for every role you add: real job titles, right and wrong."""

import pytest

from app import catalog
from app.catalog import CatalogError, get_catalog, phrases, plain
from app.catalog.skills import find_skills

ALL = set(get_catalog().aliases)


@pytest.mark.parametrize(
    "role,skills,titles",
    [
        (
            "BACKEND_PYTHON",
            ["Python"],
            ["Desarrollador/a Backend Python", "Back-End Engineer", "Software Developer"],
        ),
        ("DATA_ENGINEERING", [], ["Ingeniero/a de Datos", "Senior Data Engineer", "ACME_Data Engineer"]),
        (
            "AI_LLM",
            ["Python"],
            ["Ingeniero/a Senior Python + IA", "AI Engineer", "Machine Learning Engineer"],
        ),
        ("FULL_STACK_PYTHON", ["Python"], ["Full-Stack Developer (Angular/Django)", "Fullstack Engineer"]),
        ("DATA_ANALYTICS", [], ["Analista de datos", "Data Scientist", "BI Analyst"]),
        ("JAVA", ["Java"], ["Programador/a Java Junior", "Backend Engineer", "Java Technical Lead"]),
        (
            "FRONTEND",
            [],
            ["Frontend Developer - Angular", "Desarrolladores/as React", "Senior FrontEnd Engineer"],
        ),
        ("DEVOPS", [], ["Senior DevSecOps Engineer", "Site Reliability Engineer", "Ingeniero/a Cloud AWS"]),
        (
            "QA",
            [],
            ["QA Automation Tester - Web & Backend", "Senior Automation QA Engineer (Python)", "QA/Testers"],
        ),
        ("PRODUCT_MANAGER", [], ["Senior Product Manager", "Technical Product Owner IA", "Product Lead"]),
        (
            "PROJECT_MANAGER",
            [],
            ["Jefe/a de Proyecto", "PMO | Híbrido Barcelona", "Technical Program Manager"],
        ),
        (
            "PRODUCT_DESIGNER",
            [],
            ["Staff Product Designer, AI Models", "UX/UI Engineer", "Diseñador/a Gráfico/a"],
        ),
        ("MARKETING", [], ["Field Marketing Manager, Europe", "SEO Specialist", "Growth Manager"]),
        (
            "FINANCE",
            [],
            ["Senior Accountant", "Accounts Payable Clerk", "Técnico/a Contable", "FP&A Specialist"],
        ),
        (
            "SALES",
            [],
            ["Enterprise Account Executive", "Gerente de Ventas B2B", "Sales Development Representative"],
        ),
        ("CUSTOMER_SUCCESS", [], ["Customer Success Manager, EMEA", "Agente de Soporte Operacional"]),
        ("PEOPLE", [], ["Senior Recruiter, Security", "HR Generalist", "Técnico/a de Selección"]),
    ],
)
def test_titles_of_each_role(role, skills, titles):
    for title in titles:
        assert role in get_catalog().strengths(title, skills), title


@pytest.mark.parametrize(
    "role,titles",
    [
        (
            "BACKEND_PYTHON",
            ["Engineering Manager - Python", "Backend Engineer (Golang)", "Python Specialist - AI Trainer"],
        ),
        ("DATA_ENGINEERING", ["Account Executive, Data Platform", "SAP BW Developer (Data Engineer)"]),
        (
            "AI_LLM",
            ["Responsable Desarrollo de Negocio - AI for Software Engineering", "AI FrontEnd Engineer"],
        ),
        ("FULL_STACK_PYTHON", ["Fullstack Engineer (Java/Angular) + IA"]),
        ("DEVOPS", ["Ingeniero/a de Sistemas Radar", "Senior Data Platform Engineer"]),
        ("PRODUCT_DESIGNER", ["Staff Product Manager, Core UX"]),
        ("PRODUCT_MANAGER", ["Product Marketing Manager", "Head of Product Design"]),
        ("FINANCE", ["Account Executive", "Senior Product Manager, Billing Engine"]),
        ("SALES", ["Sales Engineer (EU)", "Salesforce Developer", "Sales Recruiter (EMEA)"]),
        ("PEOPLE", ["AI Research Scientist | Up to $200/hr", "Workday Absence Senior Analyst"]),
    ],
)
def test_titles_that_only_look_like_the_role(role, titles):
    for title in titles:
        assert role not in get_catalog().strengths(title, ALL), title


def test_every_role_has_a_test():
    marks = test_titles_of_each_role.pytestmark[0].args[1]
    assert {role for role, *_ in marks} == {
        key for key, role in get_catalog().roles.items() if not role.custom
    }


def test_a_role_needs_its_skills():
    assert "BACKEND_PYTHON" not in get_catalog().strengths("Backend Engineer", ["Go"])
    found = get_catalog().strengths("Python Backend Engineer", ["Python", "ETL"])
    assert (found["BACKEND_PYTHON"], found["DATA_ENGINEERING"]) == (1.0, 0.6)


def test_phrases():
    assert phrases(["back end*"]).search(plain("Desarrollador/a Back-End"))
    assert phrases(["ai ... engineer"]).search(plain("AI Platform Engineer"))
    assert not phrases(["hr"]).search("three")
    assert plain("Técnico/a de Selección") == "tecnico de seleccion"


def test_skills_are_found_as_whole_words():
    found = find_skills(
        "Job", "JavaScript, C++, Node.js and CI / CD\nNice to have\nSpring Boot, Blender", ["Blender"]
    )
    assert found == {
        "JavaScript": True,
        "C++": True,
        "Node.js": True,
        "CI/CD": True,
        "Spring": False,
        "Blender": False,
    }


def test_a_role_file_with_a_mistake_says_what_is_wrong():
    shared = {"families": {"software": {}}, "stacks": {}, "exclude_sets": {}}
    good = {"name": "X", "family": "software", "titles": ["x"], "searches": ["x"]}
    assert catalog.parse_role("ROLE", good, shared, ALL).key == "ROLE"
    for change, message in (
        ({"title": ["x"]}, "unknown field: title"),
        ({"titles": []}, "'titles' cannot be empty"),
        ({"titles": "x"}, "must be a list"),
        ({"family": "cooking"}, "unknown family"),
        ({"skills": ["Pyton"]}, "not in skills.toml: Pyton"),
    ):
        with pytest.raises(CatalogError, match=message):
            catalog.parse_role("ROLE", good | change, shared, ALL)
