"""Local, deterministic bookstore with independently maintained OpenAPI contracts."""

import asyncio
import json
import os
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Literal, Self, cast

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi import Path as PathParameter
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
)

from .defects import Defect, Defects

API_KEY = "bookstore-demo-key"
BEARER = "bookstore-demo-bearer"
MAX_WIRE_INTEGER = 2**53 - 1
V1_PAGE_LIMIT = 50
V2_PAGE_LIMIT = 25
SPEC_DIR = Path(__file__).resolve().parents[1] / "specs"
SEED_BOOKS = (
    {
        "title": "The Paper Orchard",
        "author": "Mina Shah",
        "price_cents": 1599,
        "description": "Essays on the orchards that once bordered a growing city.",
    },
    {"title": "Waterline Atlas", "author": "Avery Chen", "price_cents": 1299},
    {"title": "Night Trains", "author": "Teresa Costa", "price_cents": 0},
    {"title": "Field Notes from São Paulo", "author": "Dara King", "price_cents": 2500},
    {"title": "Small Hours", "author": "Avery Chen", "price_cents": 1100},
    {"title": "Rivers in Winter", "author": "Ana Ribeiro", "price_cents": 1800},
)
USERS = {
    1: {"id": 1, "name": "Avery Chen"},
    2: {"id": 2, "name": "Dara King"},
}


def json_integer(value: object) -> object:
    # JSON Schema treats numbers without a fractional part as integers.
    if (
        isinstance(value, Decimal)
        and -MAX_WIRE_INTEGER <= value <= MAX_WIRE_INTEGER
        and value == value.to_integral_value()
    ):
        return int(value)
    return value


ShortText = Annotated[str, StringConstraints(min_length=1, max_length=80)]
Integer = Annotated[int, BeforeValidator(json_integer)]
Price = Annotated[Integer, Field(ge=0, le=100_000)]
RecordId = Annotated[int, PathParameter(ge=1, le=MAX_WIRE_INTEGER)]
BodyRecordId = Annotated[Integer, Field(ge=1, le=MAX_WIRE_INTEGER)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @classmethod
    def parse_body(cls, body: object) -> Self:
        try:
            return cls.model_validate(body)
        except ValidationError:
            raise ApiError(400, "Request does not match the API contract") from None


class BookCreate(Payload):
    # The route handles the lower title bound so it can exercise the bad branch.
    title: Annotated[str, StringConstraints(max_length=80)]
    author: ShortText
    price_cents: Price
    subtitle: Annotated[str, StringConstraints(max_length=80)] | None = None
    description: Annotated[str, StringConstraints(max_length=2000)] | None = None
    tags: Annotated[list[ShortText], Field(max_length=8)] = Field(default_factory=list)


class BookPatch(Payload):
    price_cents: Price


class OrderCreate(Payload):
    user_id: BodyRecordId
    book_id: BodyRecordId
    quantity: Annotated[Integer, Field(ge=1, le=5)]


class OrderCreateV2(OrderCreate):
    shipping_method: Literal["standard", "express"]


@dataclass
class Bookstore:
    # Seed books cannot collide with IDs returned by the create operation.
    books: dict[int, dict[str, object]] = field(
        default_factory=lambda: {
            index: {"id": index, "tags": [], **book} for index, book in enumerate(SEED_BOOKS, 1)
        }
    )
    orders: dict[int, dict[str, object]] = field(default_factory=dict)
    created_books: set[int] = field(default_factory=set)
    warm_books: set[int] = field(default_factory=set)
    stale_prices: set[int] = field(default_factory=set)
    retained_books: set[int] = field(default_factory=set)
    lost_orders: set[int] = field(default_factory=set)
    next_book_id: int = 1001
    next_order_id: int = 1


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        message: str,
        defect: Defect | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.defect = defect
        self.headers = headers or {}


def reject_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant {value}")


async def read_json_body(request: Request) -> object:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise ApiError(400, "Content-Type must be application/json")
    try:
        return json.loads(
            (await request.body()).decode("utf-8"),
            parse_int=Decimal,
            parse_float=Decimal,
            parse_constant=reject_json_constant,
        )
    except (ValueError, InvalidOperation, RecursionError):
        raise ApiError(400, "Request body must contain valid JSON") from None


def require_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    if x_api_key != API_KEY:
        raise ApiError(401, "A valid X-API-Key is required")


def valid_bearer(authorization: str | None) -> bool:
    scheme, _, token = (authorization or "").partition(" ")
    return scheme.lower() == "bearer" and token.strip() == BEARER


def require_bearer(authorization: Annotated[str | None, Header()] = None) -> None:
    if not valid_bearer(authorization):
        raise ApiError(
            401, "A valid Bearer token is required", headers={"WWW-Authenticate": "Bearer"}
        )


def create_app(variant: str = "correct", *, markers: bool = True) -> FastAPI:
    if variant not in {"correct", "defective", "v2"}:
        raise ValueError("DEMO_VARIANT must be correct, defective, or v2")
    is_v2 = variant == "v2"
    defects = Defects(variant, markers)
    store = Bookstore()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    def lookup_book(book_id: int) -> dict[str, object]:
        try:
            return store.books[book_id]
        except KeyError:
            raise ApiError(404, "Book not found") from None

    def book_state_fault(book_id: int) -> Defect | None:
        if book_id in store.retained_books:
            return Defect.BOOK_NOT_DELETED
        if book_id in store.stale_prices:
            return Defect.PRICE_NOT_SAVED
        return None

    @app.exception_handler(ApiError)
    async def api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            {"message": str(exc)}, exc.status, headers=exc.headers | defects.headers(exc.defect)
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_payload(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"message": "Request does not match the API contract"}, 400)

    @app.get("/openapi.yaml")
    async def openapi_document() -> FileResponse:
        name = "v2.yaml" if is_v2 else "v1.yaml"
        return FileResponse(SPEC_DIR / name, media_type="application/yaml")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/reset", status_code=204, dependencies=[Depends(require_bearer)])
    async def reset() -> Response:
        nonlocal store
        store = Bookstore()
        return Response(status_code=204)

    @app.get("/books", dependencies=[Depends(require_key)])
    async def list_books(
        limit: Annotated[int, Query(ge=1, le=V1_PAGE_LIMIT)] = 20,
        offset: Annotated[int, Query(ge=0, le=MAX_WIRE_INTEGER)] = 0,
        author: str | None = None,
    ) -> JSONResponse:
        if is_v2:
            if author is not None and not 1 <= len(author) <= 80:
                raise ApiError(400, "author must contain between 1 and 80 characters")
            if defects.active(Defect.PAGE_LIMIT_REDUCED) and limit > V2_PAGE_LIMIT:
                raise ApiError(
                    400, f"limit must be at most {V2_PAGE_LIMIT}", Defect.PAGE_LIMIT_REDUCED
                )
        if defects.active(Defect.MAX_PAGE_ERROR) and limit == V1_PAGE_LIMIT:
            raise ApiError(500, "Could not allocate catalogue page", Defect.MAX_PAGE_ERROR)

        books = [
            (book_id, book)
            for book_id, book in store.books.items()
            if not is_v2 or author is None or book["author"] == author
        ]
        page = books[offset : offset + limit]
        defect = None
        if defects.active(Defect.REPEATED_PAGE) and offset > 0:
            repeated_page = books[offset - 1 : offset - 1 + limit]
            if repeated_page != page:
                page = repeated_page
                defect = Defect.REPEATED_PAGE
        if defect is None:
            page_ids = {book_id for book_id, _ in page}
            if page_ids & store.retained_books:
                defect = Defect.BOOK_NOT_DELETED
            elif page_ids & store.stale_prices:
                defect = Defect.PRICE_NOT_SAVED
            elif store.retained_books and any(
                book_id in store.retained_books for book_id, _ in books
            ):
                # The catalogue total includes retained books outside the current page.
                defect = Defect.BOOK_NOT_DELETED
        return JSONResponse(
            {
                "items": [book for _, book in page],
                "total": len(books),
                "next_offset": offset + limit if offset + limit < len(books) else None,
            },
            headers=defects.headers(defect),
        )

    @app.post("/books", dependencies=[Depends(require_key)])
    async def create_book(body: Annotated[object, Depends(read_json_body)]) -> JSONResponse:
        payload = BookCreate.parse_body(body)
        defect = None
        if payload.title == "":
            if not defects.active(Defect.EMPTY_TITLE_ACCEPTED):
                raise ApiError(400, "title must contain at least one character")
            defect = Defect.EMPTY_TITLE_ACCEPTED
        elif defects.active(Defect.EMPTY_SUBTITLE_ERROR) and payload.subtitle == "":
            raise ApiError(500, "Could not store empty subtitle", Defect.EMPTY_SUBTITLE_ERROR)

        book_id = store.next_book_id
        book = {"id": book_id, **payload.model_dump(exclude_none=True)}
        store.next_book_id += 1
        # Negative input taking the 201 branch does not contaminate other cases.
        if defect is None:
            store.books[book_id] = book
            store.created_books.add(book_id)
        return JSONResponse(book, 201, headers=defects.headers(defect))

    @app.get("/books/{book_id}", dependencies=[Depends(require_key)])
    async def get_book(
        book_id: RecordId, authorization: Annotated[str | None, Header()] = None
    ) -> Response:
        book = lookup_book(book_id).copy()
        if (
            defects.active(Defect.VALID_KEY_REJECTED)
            and book.get("description")
            and book["tags"]
            and not valid_bearer(authorization)
        ):
            raise ApiError(401, "Catalogue key rejected", Defect.VALID_KEY_REJECTED)
        title = str(book["title"])
        if defects.active(Defect.WRONG_MEDIA_TYPE) and not title.isascii():
            return Response(
                title,
                media_type="text/plain",
                headers=defects.headers(Defect.WRONG_MEDIA_TYPE),
            )
        defect = book_state_fault(book_id)
        if defects.active(Defect.STRING_PRICE) and book["price_cents"] == 0:
            book["price_cents"] = "0"
            defect = defect or Defect.STRING_PRICE
        elif defects.active(Defect.MISSING_AUTHOR) and any(
            other_id != book_id and other["author"] == book["author"]
            for other_id, other in store.books.items()
        ):
            del book["author"]
            defect = defect or Defect.MISSING_AUTHOR
        elif (
            defect is None
            and defects.active(Defect.SLOW_BOOK)
            and book.get("description")
            and book_id not in store.warm_books
        ):
            store.warm_books.add(book_id)
            await asyncio.sleep(0.3)
            defect = Defect.SLOW_BOOK
        return JSONResponse(book, headers=defects.headers(defect))

    @app.patch("/books/{book_id}", dependencies=[Depends(require_key)])
    async def update_book(
        book_id: RecordId, body: Annotated[object, Depends(read_json_body)]
    ) -> JSONResponse:
        payload = BookPatch.parse_body(body)
        book = lookup_book(book_id)
        updated = book | {"price_cents": payload.price_cents}
        if defects.active(Defect.PRICE_NOT_SAVED) and payload.price_cents < cast(
            int, book["price_cents"]
        ):
            store.stale_prices.add(book_id)
        else:
            store.books[book_id] = updated
            store.stale_prices.discard(book_id)
        return JSONResponse(updated)

    @app.delete("/books/{book_id}", dependencies=[Depends(require_key)])
    async def delete_book(book_id: RecordId) -> Response:
        lookup_book(book_id)
        if (
            defects.active(Defect.BOOK_NOT_DELETED)
            and book_id in store.created_books
            and book_id not in store.retained_books
        ):
            store.retained_books.add(book_id)
        else:
            del store.books[book_id]
            store.created_books.discard(book_id)
            store.warm_books.discard(book_id)
            store.retained_books.discard(book_id)
            store.stale_prices.discard(book_id)
        return Response(status_code=204)

    @app.get("/users/{user_id}", dependencies=[Depends(require_bearer)])
    async def get_user(user_id: RecordId) -> JSONResponse:
        user = USERS.get(user_id)
        if user is None:
            raise ApiError(404, "User not found")
        if defects.active(Defect.UNDOCUMENTED_USER_FIELD):
            return JSONResponse(
                user | {"display_name": user["name"]},
                headers=defects.headers(Defect.UNDOCUMENTED_USER_FIELD),
            )
        return JSONResponse(user)

    @app.post("/orders", dependencies=[Depends(require_bearer)])
    async def create_order(body: Annotated[object, Depends(read_json_body)]) -> JSONResponse:
        model = (
            OrderCreateV2
            if is_v2 and isinstance(body, dict) and "shipping_method" in body
            else OrderCreate
        )
        payload = model.parse_body(body)
        if payload.user_id not in USERS:
            raise ApiError(404, "User not found")
        book = lookup_book(payload.book_id)
        if defects.active(Defect.SHIPPING_REQUIRED) and not isinstance(payload, OrderCreateV2):
            raise ApiError(400, "shipping_method is required", Defect.SHIPPING_REQUIRED)
        order_id = store.next_order_id
        store.next_order_id += 1
        requested = payload.model_dump()
        order = {"id": order_id, **requested, "status": "placed"}
        if defects.active(Defect.ORDER_NOT_SAVED) and any(
            all(previous[field] == value for field, value in requested.items())
            for previous in store.orders.values()
        ):
            store.lost_orders.add(order_id)
        else:
            store.orders[order_id] = order
        if defects.active(Defect.WRONG_ORDER_STATUS) and book["price_cents"] == 0:
            return JSONResponse(order, 202, headers=defects.headers(Defect.WRONG_ORDER_STATUS))
        return JSONResponse(order, 201)

    @app.get("/orders/{order_id}", dependencies=[Depends(require_bearer)])
    async def get_order(order_id: RecordId) -> JSONResponse:
        if order_id in store.lost_orders:
            raise ApiError(404, "Order not found", Defect.ORDER_NOT_SAVED)
        if order_id not in store.orders:
            raise ApiError(404, "Order not found")
        return JSONResponse(store.orders[order_id])

    if is_v2:

        @app.get("/catalog/summary", dependencies=[Depends(require_key)])
        async def catalogue_summary() -> dict[str, int]:
            return {"book_count": len(store.books)}

    return app


app = create_app(os.getenv("DEMO_VARIANT", "correct"), markers=os.getenv("DEMO_MARKERS") != "off")
