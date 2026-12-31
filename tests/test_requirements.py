import pytest
from conftest import FakeApi

from openprovider import Client, requirements
from openprovider.requirements import Requirement

LEGAL_TYPE = Requirement("legal_type", "Legal type", True, {"CCO": "Corporation", "CCT": "Citizen"})
TRADEMARK = Requirement("trademark", "", False, {})


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"legal_type": "CCO"}, []),
        ({"legal_type": "CCO", "trademark": "anything"}, []),
        ({}, ["legal_type is required"]),
        ({"legal_type": "XXX"}, ["legal_type must be one of CCO, CCT"]),
    ],
)
def test_problems(data: dict[str, str], expected: list[str]) -> None:
    assert requirements.problems([LEGAL_TYPE, TRADEMARK], data) == expected


def test_parsing(api: FakeApi, client: Client) -> None:
    api.objects["/domains/additional-data"] = [
        {
            "name": "legal_type",
            "description": "Legal type",
            "required": True,
            "options": [
                {"value": "CCO", "description": "Corporation"},
                {"value": "CCT", "description": "Citizen"},
            ],
        },
        {"name": "trademark", "required": False, "type": "text"},
    ]
    assert requirements.for_domain(client, ".ca") == [LEGAL_TYPE, TRADEMARK]
