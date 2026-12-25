"""Generate standalone pytest checks for captured requests."""

import json
from typing import Any

from api_sentinel.security.redact import MASK
from api_sentinel.store.spec_data import spec_data

from .reproduction import ReplayCase, credential_variable, payload

_TEST = """
def credential(name, value, authorization_scheme=None):
    if value != "[REDACTED]":
        return value
    secret = os.environ[VARIABLES[name]]
    if name.lower() == "authorization":
        scheme = "Bearer" if authorization_scheme is None else authorization_scheme
        return (scheme + " " + secret).lstrip()
    return secret


def validate_schema(value, schema, document):
    from referencing import Registry

    if not document and '"$ref"' in json.dumps(schema):
        pytest.skip("Replay with the original specification to resolve schema references")
    root = {**document, "x-api-sentinel-exported-schema": schema}
    root["$ref"] = "#/x-api-sentinel-exported-schema"
    if str(document.get("openapi", "")).startswith("3.0."):
        from openapi_schema_validator import OAS30Validator

        validator = OAS30Validator
    else:
        from jsonschema import Draft202012Validator

        validator = Draft202012Validator
    validator(root, registry=Registry()).validate(value)


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_api_regression(case):
    if case.get("skip"):
        pytest.skip(case["skip"])
    expected = case["expectation"]
    document = SPECS[case["specification"]]
    check = case["check"]
    if check not in {
        "not_a_server_error", "status_code_conformance", "content_type_conformance",
        "response_schema_conformance", "response_headers_conformance",
        "negative_data_rejection", "positive_data_acceptance", "ignored_auth", "auth_enforcement",
    }:
        pytest.skip(f"Check {check} requires API Sentinel's replay engine")

    base = os.environ.get("API_SENTINEL_BASE_URL", case["base_url"]).rstrip("/")
    if urlsplit(base).hostname not in {"127.0.0.1", "::1", "localhost"}:
        pytest.skip("Use an authorized loopback test fixture")
    headers = {key: credential(key, value, case["authorization_scheme"]) for key, value in case["headers"].items()}
    query = [(key, credential(key, value)) for key, value in case["query"]]
    cookies = {key: credential(key, value) for key, value in case["cookies"]}
    with httpx.Client(follow_redirects=False, trust_env=False, timeout=10, cookies=cookies) as client:
        response = client.request(
            case["method"], base + case["path"], headers=headers, params=query,
            content=case["body"] if case["body_base64"] is None else base64.b64decode(case["body_base64"]),
        )

    status = response.status_code
    responses = expected.get("responses", {})
    documented = next(
        (responses[key] for key in (str(status), f"{status // 100}XX", "default") if key in responses),
        None,
    )
    if check == "not_a_server_error":
        assert status < 500, status
    elif check == "status_code_conformance":
        assert documented is not None, status
    elif check == "negative_data_rejection":
        assert 400 <= status < 500, status
    elif check == "positive_data_acceptance":
        assert 200 <= status < 400, status
    elif check in ("ignored_auth", "auth_enforcement"):
        assert status in {401, 403}, status
    else:
        assert documented is not None, status
        media_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip()
        media = documented.get("content", {})
        matching_type = next(
            (key for key in (media_type, media_type.partition("/")[0] + "/*", "*/*") if key in media),
            None,
        )
        if check == "content_type_conformance":
            if not media:
                pytest.skip("No response media type is documented")
            assert matching_type is not None, media_type
        elif check == "response_headers_conformance":
            headers = documented.get("headers", {})
            if not headers:
                pytest.skip("No response headers are documented")
            for name, header in headers.items():
                if "$ref" in header:
                    pytest.skip(f"Response header {name} uses a referenced Header Object")
                if header.get("required"):
                    assert name in response.headers, name
                if name not in response.headers:
                    continue
                schema = header.get("schema", {})
                if schema.get("type") != "string":
                    pytest.skip(f"Response header {name} requires non-string deserialization")
                validate_schema(response.headers[name], schema, document)
        else:
            if not media:
                pytest.skip("No response content schema is documented")
            assert matching_type is not None, media_type
            schema = media[matching_type].get("schema")
            if schema is None:
                pytest.skip("No response schema is documented")
            if media_type != "application/json" and not media_type.endswith("+json"):
                pytest.skip(f"Response media type {media_type} requires non-JSON deserialization")
            validate_schema(response.json(), schema, document)
"""


def render(cases: list[ReplayCase]) -> str:
    specs: list[str] = []
    requests: list[dict[str, Any]] = []
    for item in cases:
        try:
            request = payload(item)
        except ValueError as exc:
            requests.append({"id": item.failure.id, "skip": str(exc)})
            continue
        reference = json.dumps(
            spec_data(item.specification or {}), ensure_ascii=True, sort_keys=True
        )
        if reference not in specs:
            specs.append(reference)
        requests.append({**request, "specification": specs.index(reference)})
    source = json.dumps(requests, ensure_ascii=True, sort_keys=True)
    masked = {
        name
        for request in requests
        if "skip" not in request
        for name, value in [*request["headers"].items(), *request["query"], *request["cookies"]]
        if value == MASK
    }
    variables = {name: credential_variable(name) for name in sorted(masked)}
    return (
        '"""API regressions. Requires pytest, httpx, and OpenAPI schema validators."""\n'
        "import base64\nimport json\nimport os\nfrom urllib.parse import urlsplit\n\n"
        "import httpx\nimport pytest\n\n"
        f"SPECS = [json.loads(spec) for spec in {specs!r}]\n"
        f"CASES = json.loads({source!r})\n"
        f"VARIABLES = {variables!r}\n" + _TEST
    )
