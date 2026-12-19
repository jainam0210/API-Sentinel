import pytest
import requests
import schemathesis as st
from schemathesis.core.transport import Response

from api_sentinel.contracts.config import Checks
from api_sentinel.engine.checks import check
from api_sentinel.engine.invariants import evaluate


def test_invariants():
    assert evaluate(
        "response.body.total >= len(response.body.items)", {}, {"body": {"total": 1, "items": [1]}}
    )
    assert not evaluate(
        "response.status != 201 or response.body.title == request.body.title",
        {"body": {"title": "a"}},
        {"status": 201, "body": {"title": "b"}},
    )
    for expr in [
        "__import__('os')",
        "request.__class__",
        "response.body.keys()",
        "2**9999999",
        "'x'*999999",
        "len([x for x in request])",
        "not " * 100 + "True",
    ]:
        with pytest.raises(ValueError):
            evaluate(expr, {}, {})
    with pytest.raises(TimeoutError):
        evaluate("True", {}, {}, timeout=0)


@pytest.mark.parametrize(
    "name,good,bad",
    [
        ("not_a_server_error", 200, 500),
        ("status_code_conformance", 200, 302),
        ("content_type_conformance", 200, 200),
        ("response_headers_conformance", 200, 200),
        ("response_schema_conformance", 200, 200),
        ("negative_data_rejection", 400, 200),
        ("positive_data_acceptance", 200, 400),
        ("ignored_auth", 403, 200),
    ],
)
def test_checks(name, good, bad):
    schema = {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}
    response = {
        "description": "ok",
        "headers": {"X-Count": {"required": True, "schema": {"type": "integer"}}},
        "content": {"application/json": {"schema": schema}},
    }
    op = st.openapi.from_dict(
        {
            "openapi": "3.0.3",
            "info": {"title": "x", "version": "1"},
            "paths": {
                "/x": {"get": {"responses": {"200": response, "400": {"description": "invalid"}}}}
            },
        }
    )["/x"]["GET"]
    case = op.Case()
    for ok, status in [(True, good), (False, bad)]:
        headers = {"content-type": ["application/json"], "x-count": ["1"]}
        if not ok and name == "content_type_conformance":
            headers["content-type"] = ["text/plain"]
        if not ok and name == "response_headers_conformance":
            headers.pop("x-count")
        content = b"{}" if not ok and name == "response_schema_conformance" else b'{"id":1}'
        reply = Response(
            status,
            headers,
            content,
            requests.Request("GET", "http://localhost/x").prepare(),
            0,
            True,
        )
        result = check(
            case,
            reply,
            Checks(enabled=[name]),
            {},
            {},
            negative=name == "negative_data_rejection",
            anonymous=name == "ignored_auth",
            operation_id="x",
        )
        assert result[0].result == ("pass" if ok else "fail")
