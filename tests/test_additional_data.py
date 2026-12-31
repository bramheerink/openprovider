import pytest
from conftest import FakeApi

from openprovider import Client, additional_data
from openprovider.additional_data import Specification

LEGAL_TYPE = Specification(
    "legal_type", "Legal type", True, {"CCO": "Corporation", "CCT": "Citizen"}
)
TRADEMARK = Specification("trademark", "", False, {})


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"legal_type": "CCO"}, []),
        ({"legal_type": "CCO", "trademark": "anything"}, []),
        ({}, ["legal_type is required"]),
        ({"legal_type": ""}, ["legal_type is required"]),
        ({"legal_type": "XXX"}, ["legal_type must be one of CCO, CCT"]),
    ],
)
def test_problems(data: dict[str, str], expected: list[str]) -> None:
    assert additional_data.problems([LEGAL_TYPE, TRADEMARK], data) == expected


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
    assert additional_data.get_additional_data(client, ".ca") == [LEGAL_TYPE, TRADEMARK]
