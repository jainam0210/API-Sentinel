import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from secrets import compare_digest
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from api_sentinel.cli.execution import EngineUnavailable
from api_sentinel.diff.oasdiff_runner import DiffError
from api_sentinel.security.redact import clean_text
from api_sentinel.store.repo import Conflict, Missing, Repository

from . import sse
from .ingestion import InvalidSpec, SourceUnavailable
from .routes.live import router
from .runs import Supervisor
from .services import Services

LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


def create_app(
    repository: Repository | None = None,
    supervisor: Supervisor | None = None,
    services: Services | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        repo = repository or await run_in_threadpool(Repository.open)
        runs = supervisor or Supervisor(repo)
        try:
            await run_in_threadpool(repo.interrupt_active)
            app.state.repository = repo
            app.state.supervisor = runs
            app.state.services = services or Services(repo)
            yield
        finally:
            await run_in_threadpool(runs.close)
            if repository is None:
                repo.engine.dispose()

    app = FastAPI(title="API Sentinel", version="1.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def access(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        address = request.scope.get("server")
        token = os.getenv("API_SENTINEL_TOKEN")
        try:
            host = urlsplit("//" + request.headers.get("host", "")).hostname
        except ValueError:
            host = None
        if token or host not in LOOPBACK or (address and address[0] not in LOOPBACK):
            presented = request.headers.get("Authorization", "")
            if not token or not compare_digest(presented.encode(), f"Bearer {token}".encode()):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Bearer token required"},
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173"],
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Last-Event-ID"],
    )
    app.include_router(router, prefix="/api/v1")
    app.include_router(sse.router, prefix="/api/v1")

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "detail": [
                    {"type": "invalid_request", "loc": ["request"], "msg": "Invalid request data"}
                ]
            },
        )

    @app.exception_handler(Missing)
    @app.exception_handler(Conflict)
    @app.exception_handler(InvalidSpec)
    @app.exception_handler(EngineUnavailable)
    @app.exception_handler(SourceUnavailable)
    @app.exception_handler(DiffError)
    async def domain_error(request: Request, exc: Exception) -> JSONResponse:
        statuses = {
            Missing: 404,
            Conflict: 409,
            InvalidSpec: 422,
            EngineUnavailable: 503,
            SourceUnavailable: 503,
            DiffError: 422,
        }
        return JSONResponse(
            status_code=statuses[type(exc)], content={"detail": clean_text(str(exc))}
        )

    return app


app = create_app()
