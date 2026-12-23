import httpx
import pytest

BOOK = {
    "title": "The Lantern Atlas",
    "author": "Nora Reed",
    "price_cents": 1750,
    "subtitle": "Field notes",
    "description": "Notes from small harbors.",
    "tags": ["travel", "essays"],
}
ORDER = {"user_id": 1, "book_id": 1, "quantity": 2}
MISSING_ID = 999999


def assert_error(response: httpx.Response, status: int) -> None:
    assert response.status_code == status, response.text
    error = response.json()
    assert set(error) == {"message"}
    assert isinstance(error["message"], str) and error["message"]


def test_health(client: httpx.Client) -> None:
    response = client.get("/health")
    assert response.status_code == 200, response.text
    assert response.json() == {"status": "ok"}


def test_reset_restores_seed_data(
    client: httpx.Client, api_key_headers: dict[str, str], bearer_headers: dict[str, str]
) -> None:
    placed = client.post("/orders", headers=bearer_headers, json=ORDER)
    assert placed.status_code == 201, placed.text
    order_id = placed.json()["id"]
    deleted = client.delete("/books/1", headers=api_key_headers)
    assert deleted.status_code == 204, deleted.text

    reset = client.post("/reset", headers=bearer_headers)
    assert reset.status_code == 204, reset.text
    assert reset.content == b""

    book = client.get("/books/1", headers=api_key_headers)
    assert book.status_code == 200, book.text
    assert book.json()["id"] == 1
    assert_error(client.get(f"/orders/{order_id}", headers=bearer_headers), 404)


def test_list_books_default(client: httpx.Client, api_key_headers: dict[str, str]) -> None:
    response = client.get("/books", headers=api_key_headers)
    assert response.status_code == 200, response.text
    page = response.json()
    assert [book["id"] for book in page["items"]] == [1, 2, 3, 4, 5, 6]
    assert page["total"] == 6
    assert page["next_offset"] is None


def test_list_books_pagination(client: httpx.Client, api_key_headers: dict[str, str]) -> None:
    offset = 0
    for expected_ids, next_offset in [([1, 2], 2), ([3, 4], 4), ([5, 6], None)]:
        response = client.get(
            "/books", headers=api_key_headers, params={"limit": 2, "offset": offset}
        )
        assert response.status_code == 200, response.text
        page = response.json()
        assert [book["id"] for book in page["items"]] == expected_ids
        assert page["total"] == 6
        assert page["next_offset"] == next_offset
        offset = page["next_offset"]


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 51}, {"offset": -1}],
    ids=["low-limit", "high-limit", "offset"],
)
def test_list_books_invalid_pagination(
    client: httpx.Client, api_key_headers: dict[str, str], params: dict[str, int]
) -> None:
    assert_error(client.get("/books", headers=api_key_headers, params=params), 400)


@pytest.mark.usefixtures("clean_dataset")
def test_create_book(client: httpx.Client, api_key_headers: dict[str, str]) -> None:
    response = client.post("/books", headers=api_key_headers, json=BOOK)
    assert response.status_code == 201, response.text
    book = response.json()
    assert type(book["id"]) is int and book["id"] > 0
    assert {field: book[field] for field in BOOK} == BOOK


@pytest.mark.parametrize(
    "payload",
    [
        {"author": "Nora Reed", "price_cents": 1750},
        {**BOOK, "title": ""},
        {**BOOK, "price_cents": -1},
    ],
    ids=["missing-title", "empty-title", "negative-price"],
)
def test_create_book_invalid(
    client: httpx.Client, api_key_headers: dict[str, str], payload: dict[str, object]
) -> None:
    assert_error(client.post("/books", headers=api_key_headers, json=payload), 400)


def test_get_book(client: httpx.Client, api_key_headers: dict[str, str]) -> None:
    response = client.get("/books/1", headers=api_key_headers)
    assert response.status_code == 200, response.text
    book = response.json()
    assert book["id"] == 1
    assert isinstance(book["title"], str) and book["title"]
    assert isinstance(book["author"], str) and book["author"]
    assert type(book["price_cents"]) is int and 0 <= book["price_cents"] <= 100000
    assert isinstance(book["tags"], list)


@pytest.mark.parametrize(
    ("book_id", "status"), [(0, 400), (MISSING_ID, 404)], ids=["invalid", "missing"]
)
def test_get_book_bad_id(
    client: httpx.Client, api_key_headers: dict[str, str], book_id: int, status: int
) -> None:
    assert_error(client.get(f"/books/{book_id}", headers=api_key_headers), status)


@pytest.mark.usefixtures("clean_dataset")
def test_update_book(client: httpx.Client, api_key_headers: dict[str, str]) -> None:
    response = client.patch("/books/1", headers=api_key_headers, json={"price_cents": 1999})
    assert response.status_code == 200, response.text
    assert response.json()["id"] == 1
    assert response.json()["price_cents"] == 1999


@pytest.mark.parametrize(
    "payload", [{}, {"price_cents": 100001}], ids=["missing-price", "high-price"]
)
def test_update_book_invalid(
    client: httpx.Client, api_key_headers: dict[str, str], payload: dict[str, int]
) -> None:
    assert_error(client.patch("/books/1", headers=api_key_headers, json=payload), 400)


@pytest.mark.parametrize(
    ("book_id", "status"), [(0, 400), (MISSING_ID, 404)], ids=["invalid", "missing"]
)
def test_update_book_bad_id(
    client: httpx.Client, api_key_headers: dict[str, str], book_id: int, status: int
) -> None:
    response = client.patch(
        f"/books/{book_id}", headers=api_key_headers, json={"price_cents": 1999}
    )
    assert_error(response, status)


@pytest.mark.usefixtures("clean_dataset")
def test_delete_book(client: httpx.Client, api_key_headers: dict[str, str]) -> None:
    response = client.delete("/books/1", headers=api_key_headers)
    assert response.status_code == 204, response.text
    assert response.content == b""


@pytest.mark.parametrize(
    ("book_id", "status"), [(0, 400), (MISSING_ID, 404)], ids=["invalid", "missing"]
)
def test_delete_book_bad_id(
    client: httpx.Client, api_key_headers: dict[str, str], book_id: int, status: int
) -> None:
    assert_error(client.delete(f"/books/{book_id}", headers=api_key_headers), status)


def test_get_user(client: httpx.Client, bearer_headers: dict[str, str]) -> None:
    response = client.get("/users/1", headers=bearer_headers)
    assert response.status_code == 200, response.text
    user = response.json()
    assert user["id"] == 1
    assert isinstance(user["name"], str) and user["name"]


@pytest.mark.parametrize(
    ("user_id", "status"), [(0, 400), (MISSING_ID, 404)], ids=["invalid", "missing"]
)
def test_get_user_bad_id(
    client: httpx.Client, bearer_headers: dict[str, str], user_id: int, status: int
) -> None:
    assert_error(client.get(f"/users/{user_id}", headers=bearer_headers), status)


@pytest.mark.usefixtures("clean_dataset")
def test_create_order(client: httpx.Client, bearer_headers: dict[str, str]) -> None:
    response = client.post("/orders", headers=bearer_headers, json=ORDER)
    assert response.status_code == 201, response.text
    order = response.json()
    assert type(order["id"]) is int and order["id"] > 0
    assert {field: order[field] for field in ORDER} == ORDER
    assert order["status"] == "placed"


@pytest.mark.parametrize("quantity", [0, 6])
def test_create_order_invalid_quantity(
    client: httpx.Client, bearer_headers: dict[str, str], quantity: int
) -> None:
    response = client.post("/orders", headers=bearer_headers, json={**ORDER, "quantity": quantity})
    assert_error(response, 400)


@pytest.mark.parametrize("field", ["user_id", "book_id"])
def test_create_order_missing_reference(
    client: httpx.Client, bearer_headers: dict[str, str], field: str
) -> None:
    response = client.post("/orders", headers=bearer_headers, json={**ORDER, field: MISSING_ID})
    assert_error(response, 404)


@pytest.mark.usefixtures("clean_dataset")
def test_get_order(client: httpx.Client, bearer_headers: dict[str, str]) -> None:
    created = client.post("/orders", headers=bearer_headers, json=ORDER)
    assert created.status_code == 201, created.text
    order_id = created.json()["id"]

    response = client.get(f"/orders/{order_id}", headers=bearer_headers)
    assert response.status_code == 200, response.text
    order = response.json()
    assert order["id"] == order_id
    assert {field: order[field] for field in ORDER} == ORDER
    assert order["status"] == "placed"


@pytest.mark.parametrize(
    ("order_id", "status"), [(0, 400), (MISSING_ID, 404)], ids=["invalid", "missing"]
)
def test_get_order_bad_id(
    client: httpx.Client, bearer_headers: dict[str, str], order_id: int, status: int
) -> None:
    assert_error(client.get(f"/orders/{order_id}", headers=bearer_headers), status)


@pytest.mark.parametrize("invalid_credentials", [False, True], ids=["missing", "invalid"])
@pytest.mark.parametrize(
    ("method", "path", "security", "payload"),
    [
        pytest.param("POST", "/reset", "bearer", None, id="reset"),
        pytest.param("GET", "/books", "key", None, id="listBooks"),
        pytest.param("POST", "/books", "key", BOOK, id="createBook"),
        pytest.param("GET", "/books/1", "key", None, id="getBook"),
        pytest.param("PATCH", "/books/1", "key", {"price_cents": 1999}, id="updateBook"),
        pytest.param("DELETE", "/books/1", "key", None, id="deleteBook"),
        pytest.param("GET", "/users/1", "bearer", None, id="getUser"),
        pytest.param("POST", "/orders", "bearer", ORDER, id="createOrder"),
        pytest.param("GET", "/orders/1", "bearer", None, id="getOrder"),
    ],
)
def test_auth_required(
    client: httpx.Client,
    method: str,
    path: str,
    security: str,
    payload: dict[str, object] | None,
    invalid_credentials: bool,
) -> None:
    headers = None
    if invalid_credentials:
        headers = (
            {"Authorization": "Bearer wrong-demo-token"}
            if security == "bearer"
            else {"X-API-Key": "wrong-demo-key"}
        )
    response = client.request(method, path, headers=headers, json=payload)
    assert_error(response, 401)
    if security == "bearer":
        assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.usefixtures("clean_dataset")
def test_book_crud_flow(client: httpx.Client, api_key_headers: dict[str, str]) -> None:
    payload = {"title": "Notes from the Canal", "author": "Jo Bell", "price_cents": 1200}
    created = client.post("/books", headers=api_key_headers, json=payload)
    assert created.status_code == 201, created.text
    book = created.json()
    path = f"/books/{book['id']}"

    fetched = client.get(path, headers=api_key_headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json() == book

    updated = client.patch(path, headers=api_key_headers, json={"price_cents": 1350})
    assert updated.status_code == 200, updated.text
    expected = {**book, "price_cents": 1350}
    assert updated.json() == expected

    fetched = client.get(path, headers=api_key_headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json() == expected

    deleted = client.delete(path, headers=api_key_headers)
    assert deleted.status_code == 204, deleted.text
    assert_error(client.get(path, headers=api_key_headers), 404)
