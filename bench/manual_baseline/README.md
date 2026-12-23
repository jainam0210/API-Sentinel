# Bookstore manual baseline

This pytest and httpx suite was written with a one-hour budget. For API behavior, the author saw
only [the v1 OpenAPI spec](../../demo/specs/v1.yaml) and [the bookstore README](../../demo/bookstore/README.md).
The author consulted [pyproject.toml](../../pyproject.toml) only for available test libraries.

Run from the repository root against a disposable local bookstore instance. The suite modifies
the catalogue and calls `POST /reset` to restore seed data and clear orders. Run it serially on
its own instance.

Start the correct demo in one terminal.

```sh
DEMO_VARIANT=correct make demo PORT=8081
```

Run the suite in another terminal.

```sh
BOOKSTORE_BASE_URL=http://127.0.0.1:8081 \
BOOKSTORE_API_KEY=bookstore-demo-key \
BOOKSTORE_BEARER_TOKEN=bookstore-demo-bearer \
uv run pytest -c pyproject.toml --confcutdir=bench/manual_baseline bench/manual_baseline
```

The values above are also the local defaults. `BOOKSTORE_BEARER_TOKEN` takes the raw token
without the `Bearer` prefix.
