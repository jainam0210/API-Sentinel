"""F-10 through the real checks: a group follows the cause of a schema failure (R-11)."""

import json
from uuid import UUID

import pytest
import requests
import schemathesis as st
from schemathesis.core.transport import Response

from api_sentinel.analysis.classify import RULES
from api_sentinel.analysis.fingerprint import violation
from api_sentinel.analysis.grouping import failure_record, summary_line
from api_sentinel.contracts.config import Checks
from api_sentinel.engine.checks import check
from tests.unit.analysis.test_classification_grouping import observation

BOOK = {
    "type": "object",
    "required": ["name", "isbn"],
    "properties": {"name": {"type": "string"}, "isbn": {"type": "string"}},
}
NAME = "response_schema_conformance"


def operation(schema, headers=None):
    response = {
        "description": "ok",
        "content": {"application/json": {"schema": schema}},
        "headers": headers or {},
    }
    return st.openapi.from_dict(
        {
            "openapi": "3.0.3",
            "info": {"title": "x", "version": "1"},
            "paths": {"/x": {"get": {"responses": {"200": response}}}},
            "components": {"schemas": {"Book": BOOK}},
        }
    )["/x"]["GET"]


def checked(schema, body, *, name=NAME, headers=None, sent=()):
    op = operation(schema, headers)
    reply = Response(
        200,
        {"content-type": ["application/json"], **dict(sent)},
        json.dumps(body).encode(),
        requests.Request("GET", "http://localhost/x").prepare(),
        0,
        True,
    )
    return check(
        op.Case(), reply, Checks(enabled=[name]), {}, {},
        negative=False, anonymous=False, operation_id="x",
    )  # fmt: skip


def messages(*args, **kwargs):
    return [c.message.removeprefix(NAME + " ") for c in checked(*args, **kwargs) if c.message]


def fingerprints(schema, body):
    """The groups the engine would file this response under."""
    checks = checked(schema, body)
    case = observation(checks=checks, body=body)
    found = {}
    for item in checks:
        if item.result == "fail":
            path, message = violation(item.name, item.message)
            failure = failure_record(
                case, RULES[NAME], item.name, 1, schema_path=path, message=message
            )
            found[failure.fingerprint] = summary_line(failure, case)
    return found


REF = {"$ref": "#/components/schemas/Book"}


def test_two_hundred_responses_with_three_causes_make_three_groups():
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": REF}}}
    broken = [{"name": "a"}, {"isbn": "b"}, {"name": "a", "isbn": 7}]
    good = {"name": "a", "isbn": "b"}
    groups = set()
    for index in range(200):
        items = [good] * (index % 5) + [broken[index % 3]]
        groups |= fingerprints(schema, {"items": items}).keys()
    assert len(groups) == 3


def test_each_missing_property_is_its_own_violation():
    assert messages(REF, {}) == ["/name (required)", "/isbn (required)"]
    both = fingerprints(REF, {})
    assert (
        both.keys()
        == fingerprints(REF, {"name": "a"}).keys() | fingerprints(REF, {"isbn": "b"}).keys()
    )
    # Each group describes its own violation, not the first one of the check.
    for field, body in (("isbn", {"name": "a"}), ("name", {"isbn": "b"})):
        (key,) = fingerprints(REF, body)
        assert both[key] == (
            f"The response violates the documented schema at /{field} (required) (status 200)"
        )


def test_the_position_in_a_list_does_not_split_a_group():
    schema = {"type": "array", "items": {"type": "string"}}
    assert messages(schema, ["a", 1, 2]) == ["/1 (type)"]
    assert fingerprints(schema, [1]).keys() == fingerprints(schema, ["a", "b", 1]).keys()


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object", "additionalProperties": REF},
        {"type": "object", "patternProperties": {"^[0-9a-f-]+$": REF}},
        {"allOf": [{"type": "object", "additionalProperties": REF}]},
    ],
)
def test_data_used_as_an_object_key_does_not_split_a_group(schema):
    groups = set()
    for number in range(13):
        body = {str(UUID(int=number)): {"name": "a", "isbn": number}}
        assert messages(schema, body) == ["/*/isbn (type)"]
        groups |= fingerprints(schema, body).keys()
    assert len(groups) == 1


def test_declared_names_beside_dynamic_keys_are_kept():
    schema = {
        "type": "object",
        "properties": {"total": {"type": "integer"}},
        "additionalProperties": {"type": "integer"},
    }
    assert messages(schema, {"total": "x"}) == ["/total (type)"]
    assert messages(schema, {"f3a1": "x"}) == ["/* (type)"]
    (result,) = checked(schema, {"total": 1, "f3a1": 2})
    assert result.result == "pass"
    assert [item.model_dump() for item in result.dynamic_keys] == [
        {"path": "", "declared": ["total"]}
    ]


def test_undeclared_properties_of_an_ordinary_object_are_not_dynamic():
    (result,) = checked(REF, {"name": "a", "isbn": "b", "extra": 1})
    assert result.dynamic_keys == []
    (closed,) = checked({**BOOK, "additionalProperties": False}, {"name": "a", "isbn": "b"})
    assert closed.dynamic_keys == []


def test_nested_maps_and_recursive_schemas():
    schema = {
        "type": "object",
        "properties": {"items": {"type": "array", "items": {"additionalProperties": REF}}},
    }
    body = {"items": [{"k1": {"name": "a", "isbn": "b"}}, {"k2": {"name": "a"}}]}
    assert messages(schema, body) == ["/items/1/*/isbn (required)"]
    (result,) = checked(schema, {"items": [{"k1": {"name": "a", "isbn": "b"}}]})
    assert [item.path for item in result.dynamic_keys] == ["/items/*"]


def test_missing_headers_are_told_apart():
    text = {"required": True, "schema": {"type": "integer"}}
    name = "response_headers_conformance"
    found = checked({}, {}, name=name, headers={"X-A": text, "X-B": text, "X-C": text},
                    sent={"x-c": ["word"]})  # fmt: skip
    assert {c.message for c in found} == {
        f"{name} /headers/X-A (required)",
        f"{name} /headers/X-B (required)",
        f"{name} /headers/X-C (type)",
    }


def test_one_response_reports_a_bounded_number_of_violations():
    names = [f"field{n}" for n in range(80)]
    assert len(checked({"type": "object", "required": names}, {})) == 20


def test_one_component_broken_in_two_places_is_two_violations():
    schema = {"type": "object", "properties": {"author": REF, "editor": REF}}
    body = {"author": {"name": "a"}, "editor": {"name": "a"}}
    assert messages(schema, body) == ["/author/isbn (required)", "/editor/isbn (required)"]


def test_a_long_broken_list_does_not_crowd_out_another_violation():
    schema = {
        "type": "object",
        "properties": {"a": {"type": "array", "items": REF}, "b": {"type": "string"}},
    }
    body = {"a": [{"name": "a"}] * 300, "b": 1}
    assert messages(schema, body) == ["/a/0/isbn (required)", "/b (type)"]
