FROM ghcr.io/astral-sh/uv:0.13.15 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
COPY scripts/install_oasdiff.sh scripts/
RUN scripts/install_oasdiff.sh /usr/local/bin
COPY pyproject.toml uv.lock alembic.ini ./
COPY src src
COPY tests/__init__.py tests/
COPY tests/fixtures tests/fixtures
RUN uv sync --locked --no-dev && useradd --create-home sentinel
USER sentinel
ENV PATH="/app/.venv/bin:$PATH"
CMD ["uvicorn", "api_sentinel.server.app:app", "--host", "127.0.0.1", "--port", "8765"]
