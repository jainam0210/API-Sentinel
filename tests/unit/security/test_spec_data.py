"""Which parts of an OpenAPI document are masked (R-06, D-log-64)."""

from copy import deepcopy

import pytest

from api_sentinel.security.redact import MASK, credential_scope
from api_sentinel.security.spec_data import spec_data

NEEDLE = "needle-9f27c1"


def schema_doc(name, schema):
    return {"components": {"schemas": {"Login": {"type": "object", "properties": {name: schema}}}}}


@pytest.mark.parametrize(
    "document",
    [
        {"paths": {"/password-reset": {"post": {"operationId": "resetPassword"}}}},
        {"components": {"responses": {"TokenMissing": {"description": "gone"}}}},
        {"components": {"parameters": {"ApiKey": {"in": "query", "name": "api_key"}}}},
        {"properties": {"token": {"$ref": "#/components/schemas/Token"}}},
        {"properties": {"token_type": {"enum": ["bearer"], "default": "bearer"}}},
        {"properties": {"kind": {"enum": [{"token": "a"}], "const": {"token": "a"}}}},
        {"properties": {"secret_kind": {"const": "a", "type": "string", "pattern": "a"}}},
        {"properties": {"token": {"description": "A token", "maxLength": 9}}},
        {"security": [{"api_key": []}, {"token_auth": ["token:read"]}]},
        {"links": {"next": {"parameters": {"token": "$response.body#/token"}}}},
        {"discriminator": {"mapping": {"token": "#/components/schemas/Token"}}},
        {"flows": {"password": {"scopes": {"token:read": "Read tokens"}}}},
        {"dependentRequired": {"password": ["password_hint"]}},
        {"x-sentinel-files": {"1": {"Token": {"type": "string", "enum": ["a"]}}}},
        {"parameters": [{"in": "query", "name": "token",
                         "examples": {"a": {"$ref": "#/components/examples/ApiToken"}}}]},
    ],
)  # fmt: skip
def test_structure_is_never_masked(document):
    assert spec_data(deepcopy(document)) == document


@pytest.mark.parametrize(
    "document",
    [
        schema_doc("password", {"type": "string", "example": NEEDLE}),
        schema_doc("password", {"type": "string", "default": NEEDLE}),
        schema_doc("password", {"type": "string", "examples": [NEEDLE]}),
        schema_doc("password", {"allOf": [{"type": "string", "default": NEEDLE}]}),
        schema_doc("password", {"type": "string", "pattern": "^n", "default": NEEDLE}),
        {"components": {"schemas": {"Token": {"type": "string", "example": NEEDLE}}}},
        {"parameters": [{"in": "query", "name": "api_key", "schema": {"default": NEEDLE}}]},
        {"parameters": [{"in": "query", "name": "api_key", "example": NEEDLE}]},
        {"parameters": [{"in": "query", "name": "api_key",
                         "examples": {"a": {"value": NEEDLE, "summary": "One"}}}]},
        {"headers": {"X-API-Key": {"schema": {"type": "string", "example": NEEDLE}}}},
        {"content": {"application/json": {"example": {"user": "ann", "password": NEEDLE}}}},
        {"content": {"application/json": {"examples": {"a": {"value": {"token": NEEDLE}}}}}},
        {"components": {"examples": {"ApiToken": {"value": NEEDLE}}}},
        {"responses": {"200": {"examples": {"application/json": {"token": NEEDLE}}}}},
        {"x-token": NEEDLE, "x-notes": {"password": NEEDLE}},
        {"token": NEEDLE},
    ],
)  # fmt: skip
def test_secret_named_samples_are_masked(document):
    assert NEEDLE not in str(spec_data(document))


def test_a_sample_its_schema_would_refuse_is_left_out_of_a_stored_copy():
    for schema in (
        {"type": "integer", "default": 41, "example": 42},
        {"type": "string", "pattern": "^n", "default": NEEDLE},
        {"type": "string", "format": "uuid", "example": NEEDLE},
        {"type": "string", "maxLength": 5, "example": "abcd"},
    ):
        stored = spec_data(schema_doc("max_tokens", schema))
        field = stored["components"]["schemas"]["Login"]["properties"]["max_tokens"]
        assert field == {k: v for k, v in schema.items() if k not in ("default", "example")}
        shown = spec_data(schema_doc("max_tokens", schema), omit=False)
        field = shown["components"]["schemas"]["Login"]["properties"]["max_tokens"]
        assert {field.get("default", MASK), field.get("example", MASK)} == {MASK}


def test_a_configured_credential_is_masked_wherever_it_appears():
    document = {"paths": {f"/{NEEDLE}": {"get": {"summary": NEEDLE}}}, "enum": [NEEDLE]}
    with credential_scope(values=[NEEDLE]):
        assert NEEDLE not in str(spec_data(document))
    assert spec_data(document) == document
