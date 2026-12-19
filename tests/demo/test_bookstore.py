from pathlib import Path
from time import monotonic
from typing import Any

import httpx
import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

from demo.bookstore.defects import DEFECT_VARIANTS, Defect

from .conftest import ClientFactory

ROOT = Path(__file__).resolve().parents[2]
KEY = {"X-API-Key": "bookstore-demo-key"}
BEARER = {"Authorization": "Bearer bookstore-demo-bearer"}
BOOK = {"title": "A Map of Salt", "author": "Mira Patel", "price_cents": 1750}
ORDER = {"user_id": 1, "book_id": 1, "quantity": 1}
MARKER = "X-Demo-Defect"


def yaml_file(path: str) -> Any:
    return yaml.safe_load((ROOT / path).read_text())


def validate_schema(schema: dict[str, Any], instance: Any, spec: dict[str, Any]) -> None:
    Draft202012Validator(
        {"components": spec["components"], **schema}, format_checker=FormatChecker()
    ).validate(instance)


def validate_response(
    spec: dict[str, Any], path: str, response: httpx.Response, expected_status: int
) -> None:
    assert response.status_code == expected_status, response.text
    assert MARKER not in response.headers
    method = response.request.method.lower()
    declared = spec["paths"][path][method]["responses"][str(expected_status)]
    if "$ref" in declared:
        name = declared["$ref"].split("/")[-1]
        declared = spec["components"]["responses"][name]
    for header, definition in declared.get("headers", {}).items():
        if definition.get("required"):
            assert header in response.headers
        if header in response.headers:
            validate_schema(definition["schema"], response.headers[header], spec)
    if "content" in declared:
        media_type = response.headers["content-type"].split(";")[0]
        validate_schema(declared["content"][media_type]["schema"], response.json(), spec)
    else:
        assert response.content == b""


@pytest.mark.parametrize("version,variant", [("v1", "correct"), ("v2", "v2")])
def test_correct_responses_conform_to_the_served_openapi(
    demo_client: ClientFactory, version: str, variant: str
) -> None:
    with demo_client(variant) as client:
        served = client.get("/openapi.yaml")
        assert served.status_code == 200
        assert served.headers["content-type"] == "application/yaml"
        assert MARKER not in served.headers
        assert served.content == (ROOT / f"demo/specs/{version}.yaml").read_bytes()
        assert client.get("/openapi.json").status_code == 404
        spec = yaml.safe_load(served.content)
        validate(spec)

        seen = set()

        def check(method: str, path: str, status: int, **kwargs: Any) -> httpx.Response:
            url = path.format(**kwargs.pop("ids", {}))
            response = client.request(method, url, **kwargs)
            validate_response(spec, path, response, status)
            seen.add((path, method.lower(), str(status)))
            return response

        def links(path: str, method: str, status: str) -> dict[str, dict[str, str]]:
            declared = spec["paths"][path][method]["responses"][status]["links"]
            return {name: link["parameters"] for name, link in declared.items()}

        book_path = "/books/{book_id}"
        user_path = "/users/{user_id}"
        order_path = "/orders/{order_id}"
        assert check("GET", "/health", 200).json() == {"status": "ok"}
        offset = 0
        ids = []
        for expected_offset in (0, 2, 4):
            assert offset == expected_offset
            page = check("GET", "/books", 200, headers=KEY, params={"limit": 2, "offset": offset})
            assert page.json()["total"] == 6
            ids.extend(book["id"] for book in page.json()["items"])
            offset = page.json()["next_offset"]
        assert offset is None
        assert ids == [1, 2, 3, 4, 5, 6]
        check("GET", "/books", 200, headers=KEY, params={"limit": 25 if version == "v2" else 50})
        check("GET", "/books", 400, headers=KEY, params={"limit": 51})
        check("GET", "/books", 401)

        if version == "v2":
            summary = check("GET", "/catalog/summary", 200, headers=KEY)
            assert summary.json() == {"book_count": 6}
            check("GET", "/catalog/summary", 401)
            filtered = check("GET", "/books", 200, headers=KEY, params={"author": "Avery Chen"})
            assert [book["id"] for book in filtered.json()["items"]] == [2, 5]

        created = check("POST", "/books", 201, headers=KEY, json=BOOK | {"subtitle": ""})
        book_ids = {"book_id": created.json()["id"]}
        assert links("/books", "post", "201") == {
            name: {"book_id": "$response.body#/id"}
            for name in ("GetCreatedBook", "UpdateCreatedBook", "DeleteCreatedBook")
        }
        assert links(book_path, "patch", "200") == {
            "GetUpdatedBook": {"book_id": "$response.body#/id"}
        }
        assert links(book_path, "delete", "204") == {
            "GetDeletedBook": {"book_id": "$request.path.book_id"}
        }
        assert check("GET", book_path, 200, headers=KEY, ids=book_ids).json() == created.json()
        check("POST", "/books", 400, headers=KEY, json=BOOK | {"title": ""})
        check("POST", "/books", 401, json=BOOK)
        patched = check(
            "PATCH", book_path, 200, headers=KEY, ids=book_ids, json={"price_cents": 1999}
        )
        assert patched.json()["price_cents"] == 1999
        assert check("GET", book_path, 200, headers=KEY, ids=book_ids).json() == patched.json()

        check("GET", book_path, 400, headers=KEY, ids={"book_id": 0})
        check("GET", book_path, 401, ids=book_ids)
        check("PATCH", book_path, 400, headers=KEY, ids=book_ids, json={"price_cents": -1})
        check("PATCH", book_path, 401, ids=book_ids, json={"price_cents": 1000})
        check("DELETE", book_path, 400, headers=KEY, ids={"book_id": "invalid"})
        check("DELETE", book_path, 401, ids=book_ids)
        check("DELETE", book_path, 204, headers=KEY, ids=book_ids)
        check("GET", book_path, 404, headers=KEY, ids=book_ids)
        check("PATCH", book_path, 404, headers=KEY, ids=book_ids, json={"price_cents": 1000})
        check("DELETE", book_path, 404, headers=KEY, ids=book_ids)

        for user_id, status in [(1, 200), (2, 200), (0, 400), (999, 404)]:
            check("GET", user_path, status, headers=BEARER, ids={"user_id": user_id})
        check("GET", user_path, 401, ids={"user_id": 1})
        order = ORDER | ({"shipping_method": "standard"} if version == "v2" else {})
        receipt = check("POST", "/orders", 201, headers=BEARER, json=order)
        order_ids = {"order_id": receipt.json()["id"]}
        assert links("/orders", "post", "201") == {
            "GetCreatedOrder": {"order_id": "$response.body#/id"},
            "GetOrderingUser": {"user_id": "$response.body#/user_id"},
        }
        assert check("GET", order_path, 200, headers=BEARER, ids=order_ids).json() == receipt.json()
        check("POST", "/orders", 400, headers=BEARER, json=order | {"quantity": 6})
        check("POST", "/orders", 401, json=order)
        check("POST", "/orders", 404, headers=BEARER, json=order | {"book_id": 999})
        check("GET", order_path, 400, headers=BEARER, ids={"order_id": -1})
        check("GET", order_path, 401, ids=order_ids)
        check("GET", order_path, 404, headers=BEARER, ids={"order_id": 999})
        assert seen == {
            (path, method, status)
            for path, path_item in spec["paths"].items()
            for method, operation in path_item.items()
            if "responses" in operation
            for status in operation["responses"]
        }


def test_reset_restores_seed_state(demo_client: ClientFactory) -> None:
    with demo_client() as client:
        assert client.post("/reset").status_code == 401
        first = client.post("/books", headers=KEY, json=BOOK).json()
        assert client.post("/orders", headers=BEARER, json=ORDER).status_code == 201
        assert client.post("/reset", headers=BEARER).status_code == 204
        assert client.get(f"/books/{first['id']}", headers=KEY).status_code == 404
        assert client.get("/orders/1", headers=BEARER).status_code == 404
        assert client.get("/books", headers=KEY).json()["total"] == 6
        assert client.post("/books", headers=KEY, json=BOOK).json() == first


def reproduce(client: httpx.Client, defect: Defect) -> list[httpx.Response]:
    match defect:
        case Defect.MAX_PAGE_ERROR:
            response = client.get("/books", headers=KEY, params={"limit": 50})
            assert response.status_code == 500
        case Defect.MISSING_AUTHOR:
            response = client.get("/books/2", headers=KEY)
            assert response.status_code == 200 and "author" not in response.json()
        case Defect.STRING_PRICE:
            response = client.get("/books/3", headers=KEY)
            assert response.status_code == 200 and response.json()["price_cents"] == "2100"
        case Defect.EMPTY_TITLE_ACCEPTED:
            response = client.post("/books", headers=KEY, json=BOOK | {"title": ""})
            assert response.status_code == 201 and response.json()["title"] == ""
        case Defect.PRICE_NOT_SAVED:
            baseline = client.get("/books/6", headers=KEY)
            patch = client.patch("/books/6", headers=KEY, json={"price_cents": 1999})
            fetched = client.get("/books/6", headers=KEY)
            assert baseline.status_code == patch.status_code == fetched.status_code == 200
            assert baseline.json()["price_cents"] == fetched.json()["price_cents"] == 1800
            assert patch.json()["price_cents"] == 1999
            assert MARKER not in baseline.headers
            return [patch, fetched]
        case Defect.BOOK_NOT_DELETED:
            created = client.post("/books", headers=KEY, json=BOOK)
            path = f"/books/{created.json()['id']}"
            removed = client.delete(path, headers=KEY)
            fetched = client.get(path, headers=KEY)
            assert (created.status_code, removed.status_code, fetched.status_code) == (
                201,
                204,
                200,
            )
            assert created.json() == fetched.json()
            cleanup = client.delete(path, headers=KEY)
            assert cleanup.status_code == 204 and MARKER not in cleanup.headers
            assert client.get(path, headers=KEY).status_code == 404
            assert MARKER not in created.headers
            return [removed, fetched]
        case Defect.WRONG_ORDER_STATUS:
            response = client.post("/orders", headers=BEARER, json=ORDER | {"quantity": 2})
            assert response.status_code == 202 and response.json()["status"] == "placed"
        case Defect.VALID_KEY_REJECTED:
            response = client.get("/books/5", headers=KEY)
            assert response.status_code == 401
        case Defect.REPEATED_PAGE:
            first = client.get("/books", headers=KEY, params={"limit": 2, "offset": 0})
            response = client.get("/books", headers=KEY, params={"limit": 2, "offset": 2})
            assert first.status_code == response.status_code == 200
            assert response.json()["items"] == first.json()["items"]
            assert response.json()["next_offset"] == 4
            assert MARKER not in first.headers
        case Defect.ORDER_NOT_SAVED:
            created = client.post("/orders", headers=BEARER, json=ORDER | {"quantity": 3})
            fetched = client.get(f"/orders/{created.json()['id']}", headers=BEARER)
            assert (created.status_code, fetched.status_code) == (201, 404)
            return [created, fetched]
        case Defect.WRONG_MEDIA_TYPE:
            response = client.get("/books/4", headers=KEY)
            assert response.status_code == 200 and response.headers["content-type"].startswith(
                "text/plain"
            )
        case Defect.SLOW_BOOK:
            start = monotonic()
            response = client.get("/books/1", headers=KEY)
            assert response.status_code == 200 and monotonic() - start >= 0.28
        case Defect.SHIPPING_REQUIRED:
            response = client.post("/orders", headers=BEARER, json=ORDER)
            assert response.status_code == 400 and "shipping_method" in response.json()["message"]
        case Defect.EMPTY_SUBTITLE_ERROR:
            response = client.post(
                "/books",
                headers=KEY,
                json=BOOK | {"subtitle": "", "description": "A story", "tags": ["fiction"]},
            )
            assert response.status_code == 500
        case Defect.UNDOCUMENTED_USER_FIELD:
            response = client.get("/users/2", headers=BEARER)
            assert response.status_code == 200 and "warehouse_zone" in response.json()
        case Defect.PAGE_LIMIT_REDUCED:
            response = client.get("/books", headers=KEY, params={"limit": 26})
            assert response.status_code == 400 and "25" in response.json()["message"]
    return [response]


@pytest.mark.parametrize("defect", list(Defect), ids=lambda defect: defect.value)
@pytest.mark.parametrize("markers", [True, False], ids=["markers-on", "markers-off"])
def test_manifest_defects_reproduce_over_http(
    demo_client: ClientFactory, defect: Defect, markers: bool
) -> None:
    with demo_client(DEFECT_VARIANTS[defect], markers=markers) as client:
        for response in reproduce(client, defect):
            assert response.headers.get(MARKER) == (defect.value if markers else None)


def test_marker_remains_a_single_join_key_when_paths_overlap(demo_client: ClientFactory) -> None:
    with demo_client("defective") as client:
        created = client.post("/books", headers=KEY, json=BOOK)
        path = f"/books/{created.json()['id']}"
        assert (
            client.patch(path, headers=KEY, json={"price_cents": 1999}).headers[MARKER] == "BKS-05"
        )
        assert client.delete(path, headers=KEY).headers[MARKER] == "BKS-06"
        assert client.get(path, headers=KEY).headers[MARKER] == "BKS-06"


@pytest.mark.parametrize("variant", ["correct", "defective", "v2"])
def test_unrelated_requests_are_unmarked(demo_client: ClientFactory, variant: str) -> None:
    with demo_client(variant) as client:
        order = ORDER | ({"shipping_method": "express"} if variant == "v2" else {})
        responses = [
            client.get("/health"),
            client.get("/openapi.yaml"),
            client.get("/books", headers=KEY, params={"offset": 1, "limit": 2}),
            client.get("/books/6", headers=KEY),
            client.get("/books/5"),
            client.get("/books", params={"limit": 50}),
            client.get("/books", headers=KEY, params={"limit": 51}),
            client.get("/books/999", headers=KEY),
            client.post("/books", headers=KEY, json=BOOK),
            client.patch("/books/6", headers=KEY, json={"price_cents": 1998}),
            client.get("/users/1", headers=BEARER),
            client.post("/orders", headers=BEARER, json=order),
            client.post("/orders", headers=BEARER, json=ORDER | {"book_id": 999}),
            client.get("/orders/999", headers=BEARER),
        ]
        assert [reply.status_code for reply in responses] == [
            200,
            200,
            200,
            200,
            401,
            401,
            400,
            404,
            201,
            200,
            200,
            201,
            404,
            404,
        ]
        assert all(MARKER not in response.headers for response in responses)


def test_manifest_covers_registry_and_v2_breaks() -> None:
    manifest = yaml_file("demo/bookstore/manifest.yaml")
    labels = yaml_file("bench/ground_truth/bookstore-v1-v2.yaml")
    defects = manifest["defects"]
    assert manifest["marker_header"] == MARKER
    assert len(defects) >= 14
    assert len(defects) == len({defect["id"] for defect in defects})
    assert {defect["id"]: defect["variant"] for defect in defects} == DEFECT_VARIANTS
    assert {defect["category"] for defect in defects} >= {
        "boundary_5xx",
        "missing_field",
        "wrong_type",
        "invalid_input_accepted",
        "inconsistent_update",
        "wrong_delete_behavior",
        "wrong_documented_status",
        "auth_inconsistency",
        "broken_pagination",
        "stateful_inconsistency",
        "wrong_content_type",
        "latency_regression",
        "breaking_spec_change",
    }
    assert {defect["expected_detection_mechanism"] for defect in defects} <= {
        "positive",
        "negative",
        "boundary",
        "stateful",
        "regression",
        "perf",
        "diff",
    }
    assert {change["id"] for change in labels["changes"] if change["breaking"]} == {
        defect["id"] for defect in defects if defect["variant"] == "v2"
    }
    assert sum(not change["breaking"] for change in labels["changes"]) >= 2
    required = (
        "description",
        "endpoint",
        "expected_behavior",
        "defective_behavior",
        "trigger_conditions",
        "expected_detection",
    )
    assert all(all(defect[field] for field in required) for defect in defects)
    for name in ("old", "new"):
        spec = yaml_file(labels[name])
        for defect in defects:
            method, path = defect["endpoint"].split(" ")
            assert method.lower() in spec["paths"][path]


def test_seeded_reads_and_order_links_on_correct_v1(demo_client: ClientFactory) -> None:
    spec = yaml_file("demo/specs/v1.yaml")
    with demo_client() as client:
        for book_id in range(1, 7):
            reply = client.get(f"/books/{book_id}", headers=KEY)
            validate_response(spec, "/books/{book_id}", reply, 200)
            assert reply.json()["id"] == book_id
        for quantity in range(1, 6):
            receipt = client.post("/orders", headers=BEARER, json=ORDER | {"quantity": quantity})
            validate_response(spec, "/orders", receipt, 201)
            fetched = client.get(f"/orders/{receipt.json()['id']}", headers=BEARER)
            validate_response(spec, "/orders/{order_id}", fetched, 200)
            assert fetched.json() == receipt.json()


def test_v2_breaks_reject_v1_valid_inputs(demo_client: ClientFactory) -> None:
    v1 = yaml_file("demo/specs/v1.yaml")
    v2 = yaml_file("demo/specs/v2.yaml")
    old_limit = v1["paths"]["/books"]["get"]["parameters"][0]["schema"]
    new_limit = v2["paths"]["/books"]["get"]["parameters"][0]["schema"]
    assert Draft202012Validator(old_limit).is_valid(26)
    assert not Draft202012Validator(new_limit).is_valid(26)
    assert Draft202012Validator(old_limit).is_valid(50)
    assert not Draft202012Validator(new_limit).is_valid(50)
    for spec, expected in [(v1, True), (v2, False)]:
        order_schema = spec["paths"]["/orders"]["post"]["requestBody"]["content"][
            "application/json"
        ]["schema"]
        assert (
            Draft202012Validator({"components": spec["components"], **order_schema}).is_valid(ORDER)
            == expected
        )
    with demo_client("correct") as old, demo_client("v2", markers=False) as new:
        for client, spec, list_status, order_status in [(old, v1, 200, 201), (new, v2, 400, 400)]:
            page = client.get("/books", headers=KEY, params={"limit": 26})
            order = client.post("/orders", headers=BEARER, json=ORDER)
            validate_response(spec, "/books", page, list_status)
            validate_response(spec, "/orders", order, order_status)
