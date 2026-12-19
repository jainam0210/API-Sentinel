"""Local, deterministic bookstore with independently maintained OpenAPI contracts."""

import asyncio
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi import Path as PathParameter
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from .defects import Defect, Defects

API_KEY = "bookstore-demo-key"
BEARER = "bookstore-demo-bearer"
SPEC_DIR = Path(__file__).resolve().parents[1] / "specs"
SEED_BOOKS = (
    ("The Paper Orchard", "Mina Shah", 1599),
    ("Waterline Atlas", "Avery Chen", 1299),
    ("Night Trains", "Teresa Costa", 2100),
    ("Field Notes from Mars", "Dara King", 2500),
    ("Small Hours", "Avery Chen", 1100),
    ("Rivers in Winter", "Mina Shah", 1800),
)
USERS = {
    1: {"id": 1, "name": "Avery Chen"},
    2: {"id": 2, "name": "Dara King"},
}


def json_integer(value: object) -> object:
    # JSON Schema treats numbers without a fractional part as integers.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


ShortText = Annotated[str, StringConstraints(min_length=1, max_length=80)]
Integer = Annotated[int, BeforeValidator(json_integer)]
Price = Annotated[Integer, Field(ge=0, le=100_000)]
RecordId = Annotated[int, PathParameter(ge=1)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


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
    user_id: Annotated[Integer, Field(ge=1)]
    book_id: Annotated[Integer, Field(ge=1)]
    quantity: Annotated[Integer, Field(ge=1, le=5)]


class OrderCreateV2(OrderCreate):
    shipping_method: Literal["standard", "express"]


@dataclass
class Bookstore:
    # Seed books cannot collide with IDs returned by the create operation.
    books: dict[int, dict[str, object]] = field(
        default_factory=lambda: {
            index: {"id": index, "title": title, "author": author, "price_cents": price, "tags": []}
            for index, (title, author, price) in enumerate(SEED_BOOKS, 1)
        }
    )
    orders: dict[int, dict[str, object]] = field(default_factory=dict)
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


def require_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    if x_api_key != API_KEY:
        raise ApiError(401, "A valid X-API-Key is required")


def require_bearer(authorization: Annotated[str | None, Header()] = None) -> None:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or token.strip() != BEARER:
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
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
        author: str | None = None,
    ) -> JSONResponse:
        if is_v2:
            if author is not None and not 1 <= len(author) <= 80:
                raise ApiError(400, "author must contain between 1 and 80 characters")
            if limit > 25:
                raise ApiError(400, "limit must be at most 25", Defect.PAGE_LIMIT_REDUCED)
        if defects.active(Defect.MAX_PAGE_ERROR) and limit == 50:
            raise ApiError(500, "Could not allocate catalogue page", Defect.MAX_PAGE_ERROR)

        books = [
            book
            for book in store.books.values()
            if not is_v2 or author is None or book["author"] == author
        ]
        repeated = defects.active(Defect.REPEATED_PAGE) and offset == 2 and limit == 2
        page_start = 0 if repeated else offset
        return JSONResponse(
            {
                "items": books[page_start : page_start + limit],
                "total": len(books),
                "next_offset": offset + limit if offset + limit < len(books) else None,
            },
            headers=defects.headers(Defect.REPEATED_PAGE if repeated else None),
        )

    @app.post("/books", dependencies=[Depends(require_key)])
    async def create_book(payload: BookCreate) -> JSONResponse:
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
        return JSONResponse(book, 201, headers=defects.headers(defect))

    @app.get("/books/{book_id}", dependencies=[Depends(require_key)])
    async def get_book(book_id: RecordId) -> Response:
        book = lookup_book(book_id).copy()
        defect = None
        if book_id == 2 and defects.active(Defect.MISSING_AUTHOR):
            del book["author"]
            defect = Defect.MISSING_AUTHOR
        elif book_id == 3 and defects.active(Defect.STRING_PRICE):
            book["price_cents"] = str(book["price_cents"])
            defect = Defect.STRING_PRICE
        elif book_id == 4 and defects.active(Defect.WRONG_MEDIA_TYPE):
            return Response(
                "Field Notes from Mars",
                media_type="text/plain",
                headers=defects.headers(Defect.WRONG_MEDIA_TYPE),
            )
        elif book_id == 5 and defects.active(Defect.VALID_KEY_REJECTED):
            raise ApiError(401, "Catalogue key rejected", Defect.VALID_KEY_REJECTED)
        elif book_id == 1 and defects.active(Defect.SLOW_BOOK):
            await asyncio.sleep(0.3)
            defect = Defect.SLOW_BOOK
        return JSONResponse(book, headers=defects.headers(defect or book_state_fault(book_id)))

    @app.patch("/books/{book_id}", dependencies=[Depends(require_key)])
    async def update_book(book_id: RecordId, payload: BookPatch) -> JSONResponse:
        book = lookup_book(book_id)
        updated = book | {"price_cents": payload.price_cents}
        defect = None
        if (
            defects.active(Defect.PRICE_NOT_SAVED)
            and payload.price_cents == 1999
            and payload.price_cents != book["price_cents"]
        ):
            store.stale_prices.add(book_id)
            defect = Defect.PRICE_NOT_SAVED
        else:
            store.books[book_id] = updated
            store.stale_prices.discard(book_id)
        return JSONResponse(updated, headers=defects.headers(defect))

    @app.delete("/books/{book_id}", dependencies=[Depends(require_key)])
    async def delete_book(book_id: RecordId) -> Response:
        lookup_book(book_id)
        defect = None
        if (
            defects.active(Defect.BOOK_NOT_DELETED)
            and book_id >= 1001
            and book_id not in store.retained_books
        ):
            store.retained_books.add(book_id)
            defect = Defect.BOOK_NOT_DELETED
        else:
            del store.books[book_id]
            store.retained_books.discard(book_id)
            store.stale_prices.discard(book_id)
        return Response(status_code=204, headers=defects.headers(defect))

    @app.get("/users/{user_id}", dependencies=[Depends(require_bearer)])
    async def get_user(user_id: RecordId) -> JSONResponse:
        user = USERS.get(user_id)
        if user is None:
            raise ApiError(404, "User not found")
        if user_id == 2 and defects.active(Defect.UNDOCUMENTED_USER_FIELD):
            return JSONResponse(
                user | {"warehouse_zone": "north"},
                headers=defects.headers(Defect.UNDOCUMENTED_USER_FIELD),
            )
        return JSONResponse(user)

    @app.post("/orders", dependencies=[Depends(require_bearer)])
    async def create_order(payload: OrderCreate | OrderCreateV2) -> JSONResponse:
        if payload.user_id not in USERS:
            raise ApiError(404, "User not found")
        lookup_book(payload.book_id)
        if is_v2 and not isinstance(payload, OrderCreateV2):
            raise ApiError(400, "shipping_method is required", Defect.SHIPPING_REQUIRED)
        if not is_v2 and isinstance(payload, OrderCreateV2):
            raise ApiError(400, "shipping_method is unavailable in v1")

        order_id = store.next_order_id
        store.next_order_id += 1
        order = {"id": order_id, **payload.model_dump(), "status": "placed"}
        if defects.active(Defect.ORDER_NOT_SAVED) and payload.quantity == 3:
            store.lost_orders.add(order_id)
            return JSONResponse(order, 201, headers=defects.headers(Defect.ORDER_NOT_SAVED))

        store.orders[order_id] = order
        if defects.active(Defect.WRONG_ORDER_STATUS) and payload.quantity == 2:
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
