# Bookstore API

A local bookstore API for browsing a catalogue, managing books, and placing orders. It starts with
six books (IDs 1 through 6), two users (IDs 1 and 2), and no orders. Catalogue and order data live
in memory and are reset when the process restarts.

Run from the repository root.

```sh
uv sync
make demo PORT=8081
```

The default URL is `http://127.0.0.1:8081`. Fetch `/health` to check that the service is up and
`/openapi.yaml` for the complete OpenAPI 3.1 contract. The editable v1 contract lives at
[demo/specs/v1.yaml](../specs/v1.yaml).

## Authentication and operations

| Routes | Local demo authentication | Behavior |
| --- | --- | --- |
| `GET /health` | None | Returns `{"status":"ok"}`. |
| `GET /books` | `X-API-Key: bookstore-demo-key` | Lists books in ascending ID order. |
| `POST /books` | API key | Creates a book and returns its record with status 201. |
| `GET /books/{book_id}` | API key | Fetches a book. |
| `PATCH /books/{book_id}` | API key | Sets the price and returns the updated book. |
| `DELETE /books/{book_id}` | API key | Removes a book and returns 204 with an empty body. |
| `GET /users/{user_id}` | `Authorization: Bearer bookstore-demo-bearer` | Fetches a seeded user. |
| `POST /orders` | Bearer | Places an order for an existing user and book. |
| `GET /orders/{order_id}` | Bearer | Fetches a placed order. |

These credentials are fixed public demo values. Invalid requests return 400. Missing or invalid
credentials return 401. Unknown record IDs return 404. A local maintenance request,
`POST /reset` with the Bearer token, restores the seeded dataset and returns 204.

## Examples

Request the first two books and pass the returned `next_offset` to fetch the next page.

```sh
curl -H 'X-API-Key: bookstore-demo-key' 'http://127.0.0.1:8081/books?limit=2&offset=0'
```

The response includes `items`, `total`, and `next_offset`. The default page size is 20 and the
v1 maximum is 50. The last page has `next_offset: null`.

Prices are whole cents. Copy the ID from a create response to fetch, update, or delete the book.

```sh
curl -H 'X-API-Key: bookstore-demo-key' -H 'Content-Type: application/json' \
  -d '{"title":"A Map of Salt","author":"Mira Patel","price_cents":1750}' \
  http://127.0.0.1:8081/books

curl -H 'Authorization: Bearer bookstore-demo-bearer' -H 'Content-Type: application/json' \
  -d '{"user_id":1,"book_id":1,"quantity":1}' \
  http://127.0.0.1:8081/orders
```

Orders accept quantities from one to five. Use the ID in the 201 response to fetch the order.

## Version 2

Run `make demo-v2 PORT=8082` to try version 2 and fetch its
[OpenAPI contract](../specs/v2.yaml) from `/openapi.yaml` on that instance.
The maximum page size is 25, and `GET /books?author=Avery%20Chen` filters by exact author name.
`GET /catalog/summary` returns the total book count and uses the catalogue API key.
Order creation requires `shipping_method` with value `standard` or `express`.
The shipping method is also returned on order receipts and reads.
