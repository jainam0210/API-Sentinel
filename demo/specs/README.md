# Bookstore API contracts

The demo serves the selected contract at `/openapi.yaml`.

| Version | Contract | Local command |
| --- | --- | --- |
| 1 | [v1.yaml](v1.yaml) | `make demo-correct PORT=8081` |
| 2 | [v2.yaml](v2.yaml) | `make demo-v2 PORT=8082` |

## Migrating to version 2

- Request a page size of at most 25. Use `next_offset` to continue paging.
- Include `shipping_method` when placing an order. The accepted values are `standard`
  and `express`. The field also appears on order receipts and reads.
- Optionally use `GET /books?author=Avery%20Chen` to match the author's name exactly
  or fetch the catalogue count at `GET /catalog/summary` with the catalogue API key.
