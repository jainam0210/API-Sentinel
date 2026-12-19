import hashlib
import json

import jsonschema
import pytest
import schemathesis as st

from api_sentinel.engine.phases.generate import generate, user_cases

SCHEMA = {"type": "integer", "minimum": 0, "maximum": 1000}


def operation(schema=SCHEMA, *, parameters=False):
    path = "/x/{id}" if parameters else "/x"
    params = (
        [
            {"in": location, "name": name, "required": True, "schema": SCHEMA}
            for location, name in [
                ("path", "id"),
                ("query", "offset"),
                ("header", "X-Count"),
                ("cookie", "batch"),
            ]
        ]
        if parameters
        else []
    )
    return st.openapi.from_dict(
        {
            "openapi": "3.0.3",
            "info": {"version": "1", "title": "test"},
            "paths": {
                path: {
                    "parameters": params,
                    "post": {
                        "requestBody": {
                            "required": True,
                            "content": {"application/json": {"schema": schema, "example": 51}},
                        },
                        "responses": {"200": {"description": "ok"}},
                    },
                }
            },
        }
    )[path]["POST"]


def cases(phase):
    out = []
    users = user_cases("cases: [{operation: 'POST /x', body: 17}]")
    generate(operation(), phase, 42, 50, lambda c: out.append(c.body), None, users["POST /x"])
    return out


@pytest.mark.parametrize("phase", ["positive", "negative"])
def test_generated(phase):
    values = cases(phase)
    assert len(values) > 5
    validator = jsonschema.Draft4Validator(SCHEMA)
    assert all(validator.is_valid(x) == (phase == "positive") for x in values)

    def digest(seq):
        return hashlib.sha256(
            json.dumps(
                seq,
                sort_keys=True,
                default=lambda x: x.hex() if isinstance(x, bytes) else type(x).__name__,
            ).encode()
        ).hexdigest()

    def trace(seed):
        requests = []

        def collect(case):
            requests.append(
                [
                    case.method,
                    case.path,
                    case.path_parameters,
                    case.query,
                    case.cookies,
                    dict(case.headers or {}),
                    case.media_type,
                    case.body,
                ]
            )

        generate(operation(parameters=True), phase, seed, 20, collect, None, [])
        assert len(requests) == 20
        assert any(all(row[2:6]) for row in requests)
        return digest(requests)

    assert trace(42) == trace(42) != trace(73)


def test_edges():
    values = cases("boundary")
    assert all(i in values for i in [-1, 0, 1, 999, 1000, 1001])
    assert cases("examples") == [51]
    assert cases("user") == [17]


def test_shrink():
    from hypothesis import strategies

    from api_sentinel.contracts import CaseRecord
    from api_sentinel.engine.capture import metrics
    from api_sentinel.engine.phases.generate import property_cases

    op = operation()
    seen = []
    pairs = []

    def send(case):
        seen.append(case.body)
        return CaseRecord.model_validate(
            {
                "id": str(len(seen)),
                "run_id": "r",
                "operation_id": "x",
                "phase": "positive",
                "kind": "positive",
                "request": {"method": "POST", "path_template": "/x", "body": case.body},
                "response": None,
                "elapsed_ms": 0,
                "checks": [
                    {"name": "schema", "result": "fail" if case.body["trigger"] == "" else "pass"}
                ],
            }
        )

    @strategies.composite
    def bodies(draw):
        count = draw(strategies.integers(0, 1000))
        return op.Case(body={"trigger": "" if count >= 25 else "ok", "items": ["payload"] * count})

    property_cases(bodies(), 42, 100, send, lambda a, b: pairs.append((a, b)))
    original, final = pairs[0]
    assert original.request.body == next(x for x in seen if x["trigger"] == "")
    assert final.request.body["trigger"] == "" and len(final.request.body["items"]) == 25
    before, after = metrics(original.request.body), metrics(final.request.body)
    assert all(after[k] < before[k] for k in before)


def test_structured_edges():
    from api_sentinel.engine.phases.generate import boundary

    def bodies(schema):
        return [case.body for case in boundary(operation(schema), 50)]

    strings = bodies({"type": "string", "minLength": 2, "maxLength": 5})
    assert {1, 2, 3, 4, 5, 6} <= {len(v) for v in strings if isinstance(v, str)}
    arrays = bodies({"type": "array", "items": {"type": "integer"}, "minItems": 1, "maxItems": 3})
    assert {0, 1, 2, 3, 4} <= {len(v) for v in arrays if isinstance(v, list)}
    enum = bodies({"type": "string", "enum": ["yes", "no"]})
    assert (
        "yes" in enum
        and "no" in enum
        and any(isinstance(v, str) and v not in ("yes", "no") for v in enum)
    )
    objects = bodies(
        {
            "type": "object",
            "properties": {"x": {"type": "string"}},
            "required": ["x"],
            "additionalProperties": False,
        }
    )
    assert {} in objects and {"x": None} in objects and {"x": ""} in objects
    assert any(isinstance(v, dict) and set(v) - {"x"} for v in objects)


def test_boundary_formats():
    from api_sentinel.engine.phases.generate import boundary

    for fmt, bad in [("date", "2025-02-30"), ("uuid", "not-a-uuid")]:
        cases = list(boundary(operation({"type": "string", "format": fmt}), 30))
        assert any(case.body == bad for case in cases)
        assert any(case.headers.get("Content-Type") == "text/plain" for case in cases)
    assert any(
        isinstance(case.body, str) and not case.body.isascii()
        for case in boundary(operation({"type": "string"}), 20)
    )
