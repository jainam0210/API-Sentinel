import json
import re
from decimal import Decimal
from pathlib import Path
from time import monotonic
from typing import Any

import httpx
import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker, validators
from openapi_spec_validator import validate

from demo.bookstore.defects import DEFECT_VARIANTS, Defect

from .conftest import ClientFactory

ROOT = Path(__file__).resolve().parents[2]
KEY = {"X-API-Key": "bookstore-demo-key"}
BEARER = {"Authorization": "Bearer bookstore-demo-bearer"}
BOOK = {"title": "A Map of Salt", "author": "Mira Patel", "price_cents": 1750}
ORDER = {"user_id": 1, "book_id": 1, "quantity": 1}
MARKER = "X-Demo-Defect"
JSON = {"Content-Type": "application/json"}


def is_exact_integer(checker: Any, value: Any) -> bool:
    if isinstance(value, Decimal):
        return value.is_finite() and value == value.to_integral_value()
    return Draft202012Validator.TYPE_CHECKER.is_type(value, "integer")


ExactValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", is_exact_integer),
)


def yaml_file(path: str) -> Any:
    return yaml.safe_load((ROOT / path).read_text())


def test_manual_baseline_readme_covers_only_v1() -> None:
    readme = (ROOT / "demo/bookstore/README.md").read_text()
    assert "../specs/v1.yaml" in readme
    assert not re.search(
        r"\bv2\b|\bversion\s+2\b|\bdefects?\b|shipping_method|manifest\.yaml|ground_truth|x-demo-defect",
        readme,
        re.IGNORECASE,
    )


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

        def links(path: str, method: str, status: str) -> dict[str, Any]:
            return spec["paths"][path][method]["responses"][status]["links"]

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
            name: {"operationId": operation, "parameters": {"book_id": "$response.body#/id"}}
            for name, operation in [
                ("GetCreatedBook", "getBook"),
                ("UpdateCreatedBook", "updateBook"),
                ("DeleteCreatedBook", "deleteBook"),
            ]
        }
        assert links(book_path, "patch", "200") == {
            "GetUpdatedBook": {
                "operationId": "getBook",
                "parameters": {"book_id": "$response.body#/id"},
            }
        }
        assert links(book_path, "delete", "204") == {
            "GetDeletedBook": {
                "operationId": "getBook",
                "parameters": {"book_id": "$request.path.book_id"},
            }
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
            "GetCreatedOrder": {
                "operationId": "getOrder",
                "parameters": {"order_id": "$response.body#/id"},
            },
            "GetOrderingUser": {
                "operationId": "getUser",
                "parameters": {"user_id": "$response.body#/user_id"},
            },
            "PlaceSameOrder": {"operationId": "createOrder", "requestBody": "$request.body"},
        }
        assert check("GET", order_path, 200, headers=BEARER, ids=order_ids).json() == receipt.json()
        check("POST", "/orders", 400, headers=BEARER, json=order | {"quantity": 6})
        check("POST", "/orders", 401, json=order)
        check("POST", "/orders", 404, headers=BEARER, json=order | {"book_id": 999})
        check("GET", order_path, 400, headers=BEARER, ids={"order_id": -1})
        check("GET", order_path, 401, ids=order_ids)
        check("GET", order_path, 404, headers=BEARER, ids={"order_id": 999})
        assert spec["paths"]["/reset"]["post"]["x-test-environment-only"] is True
        check("POST", "/reset", 401)
        check("POST", "/reset", 204, headers=BEARER)
        assert seen == {
            (path, method, status)
            for path, path_item in spec["paths"].items()
            for method, operation in path_item.items()
            if "responses" in operation
            for status in operation["responses"]
        }


def test_v1_json_requests_match_schema_before_numeric_coercion(demo_client: ClientFactory) -> None:
    spec = yaml_file("demo/specs/v1.yaml")
    cases = [
        (
            "POST",
            "/books",
            {},
            KEY,
            201,
            [
                (BOOK, True),
                (BOOK | {"title": "海の本", "subtitle": None, "description": None}, True),
                (BOOK | {"title": "📚" * 80, "tags": ["旅"] * 8}, True),
                (BOOK | {"title": "📚" * 81}, False),
                (BOOK | {"author": ""}, False),
                (BOOK | {"price_cents": 100_000}, True),
                (BOOK | {"price_cents": 100_001}, False),
                (BOOK | {"tags": ["fiction"] * 9}, False),
                (BOOK | {"tags": [""]}, False),
                (BOOK | {"description": "x" * 2001}, False),
                (BOOK | {"subtitle": "x" * 81}, False),
                (BOOK | {"subtitle": 1}, False),
                (BOOK | {"unknown": None}, False),
                ({"title": BOOK["title"], "author": BOOK["author"]}, False),
                (None, False),
                ([], False),
            ],
        ),
        (
            "PATCH",
            "/books/{book_id}",
            {"book_id": 1},
            KEY,
            200,
            [
                ({"price_cents": 0}, True),
                ({"price_cents": True}, False),
                ({"price_cents": -1}, False),
                ({"price_cents": "1000"}, False),
                ({"price_cents": None}, False),
                ({"price_cents": 2.5}, False),
                ({}, False),
                ({"price_cents": 1000, "author": "Mira Patel"}, False),
            ],
        ),
        (
            "POST",
            "/orders",
            {},
            BEARER,
            201,
            [
                (ORDER, True),
                (ORDER | {"quantity": 5}, True),
                (ORDER | {"quantity": 6}, False),
                (ORDER | {"quantity": 0}, False),
                (ORDER | {"book_id": False}, False),
                (ORDER | {"user_id": 0}, False),
                (ORDER | {"shipping_method": "standard"}, False),
                ({"user_id": 1, "book_id": 1}, False),
            ],
        ),
    ]
    exact_numbers = {
        "/books": [
            ('{"title":"Atlas","author":"Mira","price_cents":0e-40}', True),
            ('{"title":"Atlas","author":"Mira","price_cents":100000.000000000000001}', False),
        ],
        "/books/{book_id}": [
            ('{"price_cents":1.000}', True),
            ('{"price_cents":-0.00000000000000000000000000000000000000000000001}', False),
        ],
        "/orders": [
            ('{"user_id":1,"book_id":1,"quantity":1.00000000000000000000}', True),
            ('{"user_id":1,"book_id":1,"quantity":0.99999999999999999999}', False),
            ('{"user_id":1,"book_id":1,"quantity":1.00000000000000000001}', False),
            ('{"user_id":1,"book_id":1,"quantity":50e-1}', True),
            ('{"user_id":1,"book_id":9007199254740992,"quantity":1}', False),
        ],
    }
    with demo_client() as client:
        for method, path, ids, auth, success, examples in cases:
            content = spec["paths"][path][method.lower()]["requestBody"]["content"]
            validator = ExactValidator(
                {
                    "components": spec["components"],
                    **content["application/json"]["schema"],
                }
            )
            url = path.format(**ids)
            for raw, valid in [
                (json.dumps(body), valid) for body, valid in examples
            ] + exact_numbers[path]:
                body = json.loads(raw, parse_float=Decimal, parse_int=Decimal)
                assert validator.is_valid(body) == valid, raw
                response = client.request(method, url, headers=auth | JSON, content=raw)
                validate_response(spec, path, response, success if valid else 400)
            valid_body = json.dumps(examples[0][0])
            for headers, raw in [
                (auth, valid_body),
                (auth | {"Content-Type": "text/plain"}, valid_body),
                (auth | JSON, ""),
                (auth | JSON, "{"),
                (auth | JSON, '{"quantity":NaN}'),
            ]:
                validate_response(
                    spec, path, client.request(method, url, headers=headers, content=raw), 400
                )


def test_v1_url_parameters_match_schema_bounds(demo_client: ClientFactory) -> None:
    spec = yaml_file("demo/specs/v1.yaml")
    with demo_client() as client:
        parameters = spec["paths"]["/books"]["get"]["parameters"]
        for parameter in parameters:
            name, schema = parameter["name"], parameter["schema"]
            values = [
                schema["minimum"] - 1,
                schema["minimum"],
                schema["maximum"],
                schema["maximum"] + 1,
                1.5,
                "",
            ]
            if name == "offset":
                values.append(Decimal("1" + "0" * 4300))
            for value in values:
                valid = ExactValidator(schema).is_valid(value)
                page = client.get("/books", headers=KEY, params={name: str(value)})
                validate_response(spec, "/books", page, 200 if valid else 400)
                if name == "offset" and value == schema["maximum"]:
                    assert page.json()["items"] == []

        for path, parameter, auth in [
            ("/books/{book_id}", spec["components"]["parameters"]["BookId"], KEY),
            ("/users/{user_id}", spec["paths"]["/users/{user_id}"]["get"]["parameters"][0], BEARER),
            (
                "/orders/{order_id}",
                spec["paths"]["/orders/{order_id}"]["get"]["parameters"][0],
                BEARER,
            ),
        ]:
            schema = parameter["schema"]
            for value in [
                schema["minimum"] - 1,
                schema["maximum"],
                schema["maximum"] + 1,
                1.5,
                "book",
            ]:
                valid = Draft202012Validator(schema).is_valid(value)
                response = client.get(path.format(**{parameter["name"]: value}), headers=auth)
                validate_response(spec, path, response, 404 if valid else 400)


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
            same_author = BOOK | {"title": "Summer Tides"}
            created = client.post("/books", headers=KEY, json=BOOK)
            assert client.post("/books", headers=KEY, json=same_author).status_code == 201
            response = client.get(f"/books/{created.json()['id']}", headers=KEY)
            assert response.status_code == 200 and "author" not in response.json()
        case Defect.STRING_PRICE:
            created = client.post("/books", headers=KEY, json=BOOK | {"price_cents": 0})
            assert created.status_code == 201
            response = client.get(f"/books/{created.json()['id']}", headers=KEY)
            assert response.status_code == 200 and response.json()["price_cents"] == "0"
        case Defect.EMPTY_TITLE_ACCEPTED:
            response = client.post("/books", headers=KEY, json=BOOK | {"title": ""})
            assert response.status_code == 201 and response.json()["title"] == ""
        case Defect.PRICE_NOT_SAVED:
            created = client.post("/books", headers=KEY, json=BOOK)
            path = f"/books/{created.json()['id']}"
            baseline = client.get(path, headers=KEY)
            price = baseline.json()["price_cents"]
            patch = client.patch(path, headers=KEY, json={"price_cents": price - 100})
            fetched = client.get(path, headers=KEY)
            assert baseline.status_code == patch.status_code == fetched.status_code == 200
            assert fetched.json()["price_cents"] == price
            assert patch.json()["price_cents"] == price - 100
            assert MARKER not in baseline.headers and MARKER not in patch.headers
            return [fetched]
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
            assert MARKER not in created.headers and MARKER not in removed.headers
            return [fetched]
        case Defect.WRONG_ORDER_STATUS:
            books = client.get("/books", headers=KEY).json()["items"]
            free_book = next(book for book in books if book["price_cents"] == 0)
            response = client.post(
                "/orders", headers=BEARER, json=ORDER | {"book_id": free_book["id"]}
            )
            assert response.status_code == 202 and response.json()["status"] == "placed"
        case Defect.VALID_KEY_REJECTED:
            created = client.post(
                "/books",
                headers=KEY,
                json=BOOK | {"description": "Coastal essays", "tags": ["travel"]},
            )
            path = f"/books/{created.json()['id']}"
            response = client.get(path, headers=KEY)
            assert response.status_code == 401
            authenticated = client.get(path, headers=KEY | BEARER)
            assert authenticated.status_code == 200 and authenticated.headers.get(MARKER) != defect
            denied = client.get(path, headers=BEARER)
            assert denied.status_code == 401 and MARKER not in denied.headers
        case Defect.REPEATED_PAGE:
            first = client.get("/books", headers=KEY, params={"limit": 2, "offset": 0})
            response = client.get("/books", headers=KEY, params={"limit": 2, "offset": 2})
            assert first.status_code == response.status_code == 200
            assert response.json()["items"][0] == first.json()["items"][-1]
            assert response.json()["next_offset"] == 4
            assert MARKER not in first.headers
        case Defect.ORDER_NOT_SAVED:
            first = client.post("/orders", headers=BEARER, json=ORDER)
            repeated = client.post("/orders", headers=BEARER, json=ORDER)
            assert repeated.json()["id"] != first.json()["id"]
            assert (
                client.get(f"/orders/{first.json()['id']}", headers=BEARER).json() == first.json()
            )
            fetched = client.get(f"/orders/{repeated.json()['id']}", headers=BEARER)
            assert (first.status_code, repeated.status_code, fetched.status_code) == (201, 201, 404)
            assert MARKER not in repeated.headers
            return [fetched]
        case Defect.WRONG_MEDIA_TYPE:
            title = "海の本"
            created = client.post("/books", headers=KEY, json=BOOK | {"title": title})
            response = client.get(f"/books/{created.json()['id']}", headers=KEY)
            assert response.status_code == 200 and response.headers["content-type"].startswith(
                "text/plain"
            )
            assert response.text == title
        case Defect.SLOW_BOOK:
            books = client.get("/books", headers=KEY).json()["items"]
            described = next(book for book in books if book.get("description"))
            path = f"/books/{described['id']}"
            start = monotonic()
            response = client.get(path, headers=KEY)
            assert response.status_code == 200 and monotonic() - start >= 0.28
            warm = client.get(path, headers=KEY)
            assert warm.status_code == 200 and warm.json() == response.json()
            assert MARKER not in warm.headers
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
            response = client.get(f"/users/{ORDER['user_id']}", headers=BEARER)
            assert response.status_code == 200
            assert response.json().get("display_name") == response.json()["name"]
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
        markdown = {"price_cents": created.json()["price_cents"] - 100}
        assert MARKER not in client.patch(path, headers=KEY, json=markdown).headers
        assert client.get(path, headers=KEY).headers[MARKER] == "BKS-05"
        assert MARKER not in client.delete(path, headers=KEY).headers
        assert client.get(path, headers=KEY).headers[MARKER] == "BKS-06"
        assert client.get("/books", headers=KEY).headers[MARKER] == "BKS-06"


def test_empty_catalogue_has_no_pagination_marker(demo_client: ClientFactory) -> None:
    with demo_client("correct") as correct, demo_client("defective") as defective:
        for client in (correct, defective):
            for book in client.get("/books", headers=KEY).json()["items"]:
                assert client.delete(f"/books/{book['id']}", headers=KEY).status_code == 204
        pages = [
            client.get("/books", headers=KEY, params={"offset": 2, "limit": 2})
            for client in (correct, defective)
        ]
        for response in pages:
            assert response.status_code == 200
            assert response.json() == {"items": [], "total": 0, "next_offset": None}
            assert MARKER not in response.headers


def test_pagination_markers_at_the_end_of_a_populated_catalogue(demo_client: ClientFactory) -> None:
    with demo_client("correct") as correct, demo_client("defective") as defective:
        catalogue = correct.get("/books", headers=KEY).json()
        total = catalogue["total"]
        for limit in (1, 3):
            params = {"offset": total, "limit": limit}
            expected = correct.get("/books", headers=KEY, params=params)
            replaced = defective.get("/books", headers=KEY, params=params)
            assert expected.json()["items"] == []
            assert replaced.json()["items"] == catalogue["items"][-1:]
            assert replaced.headers[MARKER] == "BKS-09"
            empty = defective.get("/books", headers=KEY, params=params | {"offset": total + 1})
            assert empty.json() == expected.json()
            assert MARKER not in empty.headers


@pytest.mark.parametrize("markers", [True, False], ids=["markers-on", "markers-off"])
def test_catalogue_marker_requires_returning_stale_price(
    demo_client: ClientFactory, markers: bool
) -> None:
    with demo_client("defective", markers=markers) as client:
        before = client.get("/books", headers=KEY).json()["items"][-1]
        path = f"/books/{before['id']}"
        changed = client.patch(path, headers=KEY, json={"price_cents": before["price_cents"] - 100})
        assert changed.json()["price_cents"] != before["price_cents"]
        assert MARKER not in changed.headers
        detail = client.get(path, headers=KEY)
        catalogue = client.get("/books", headers=KEY)
        assert detail.json() == catalogue.json()["items"][-1] == before
        assert (
            detail.headers.get(MARKER)
            == catalogue.headers.get(MARKER)
            == ("BKS-05" if markers else None)
        )
        elsewhere = client.get("/books", headers=KEY, params={"limit": 1})
        assert all(book["id"] != before["id"] for book in elsewhere.json()["items"])
        assert MARKER not in elsewhere.headers

        new_price = before["price_cents"] + 100
        client.patch(path, headers=KEY, json={"price_cents": new_price}).raise_for_status()
        recovered = client.get("/books", headers=KEY)
        assert recovered.json()["items"][-1]["price_cents"] == new_price
        assert MARKER not in recovered.headers


@pytest.mark.parametrize("variant", ["correct", "defective", "v2"])
def test_unrelated_requests_are_unmarked(demo_client: ClientFactory, variant: str) -> None:
    with demo_client(variant) as client:
        order = ORDER | ({"shipping_method": "express"} if variant == "v2" else {})
        responses = [
            client.get("/health"),
            client.get("/openapi.yaml"),
            client.get("/books", headers=KEY, params={"offset": 0, "limit": 2}),
            client.get("/books/6", headers=KEY),
            client.get("/books/5"),
            client.get("/books", params={"limit": 50}),
            client.get("/books", headers=KEY, params={"limit": 51}),
            client.get("/books/999", headers=KEY),
            client.post("/books", headers=KEY, json=BOOK),
            client.patch("/books/6", headers=KEY, json={"price_cents": 1998}),
            client.get("/users/999", headers=BEARER),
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
            404,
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
