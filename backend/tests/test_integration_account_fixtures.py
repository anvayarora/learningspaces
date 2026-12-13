"""Validate positive integration account fixtures without PostgreSQL."""

from __future__ import annotations

import ast
from pathlib import Path

from app.schemas.auth import OrganisationRegistration, UserCreate
from tests.synthetic_payloads import (
    organisation_registration_payload,
    user_creation_payload,
)

INTEGRATION_TESTS = Path(__file__).parent / "integration"


def _call_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _fixture_string(node: ast.expr) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) else "fixture"
            for part in node.values
        )
    raise AssertionError(f"Account fixture must use a string literal or f-string: {ast.dump(node)}")


def test_positive_integration_registration_fixtures_match_request_schema():
    organisation_names = {"Test School"}
    for source in INTEGRATION_TESTS.glob("test_*.py"):
        tree = ast.parse(source.read_text(), filename=str(source))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _call_name(node.func) not in {
                "register_org",
                "_school",
            }:
                continue
            if len(node.args) > 1 and not isinstance(node.args[1], ast.Name):
                organisation_names.add(_fixture_string(node.args[1]))

    for name in organisation_names:
        OrganisationRegistration.model_validate(organisation_registration_payload(name))


def test_positive_integration_user_fixtures_match_request_schema():
    checked = 0
    for source in INTEGRATION_TESTS.glob("test_*.py"):
        tree = ast.parse(source.read_text(), filename=str(source))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _call_name(node.func) != "create_user":
                continue
            arguments = {keyword.arg: keyword.value for keyword in node.keywords}
            assert {"email", "role"} <= arguments.keys(), source
            payload = user_creation_payload(
                email=_fixture_string(arguments["email"]),
                role=_fixture_string(arguments["role"]),
                name=(
                    _fixture_string(arguments["name"])
                    if "name" in arguments
                    else "User"
                ),
            )
            UserCreate.model_validate(payload)
            checked += 1

    assert checked > 0
