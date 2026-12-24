import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from secrets import compare_digest
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError
from starlette.concurrency import run_in_threadpool
from starlette.routing import Match
from starlette.types import Receive, Scope, Send

from api_sentinel.contracts import CONTRACT_VERSION
from api_sentinel.contracts.config import explain_invalid
from api_sentinel.diff.oasdiff_runner import DiffError
from api_sentinel.security.credentials import WeakCredential
from api_sentinel.security.redact import clean_text
from api_sentinel.security.targets import is_loopback_host
from api_sentinel.store.repo import Conflict, Missing, Repository

from . import sse
from .ingestion import InvalidSpec
from .routes.live import router
from .runs import Supervisor
from .services import Services

DEV_ORIGIN = "http://127.0.0.1:5173"
READS = frozenset({"GET", "HEAD", "OPTIONS"})
PORTS = {"http": 80, "https": 443}
# How often a running server looks for runs whose process has ended without saying so.
RECOVERY_SECONDS = 60


def trusted_origin(origin: str, host: str) -> bool:
    """Whether a page served by this server, or by the development server, sent a request."""
    if origin == DEV_ORIGIN:
        return True
    try:
        page, server = urlsplit(origin), urlsplit("//" + host)
        default = PORTS[page.scheme]
        return (page.hostname, page.port or default) == (server.hostname, server.port or default)
    except (KeyError, ValueError):
        return False


def api_path(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def dashboard_request(app: FastAPI, scope: Scope) -> bool:
    """Whether only the built dashboard would answer: a read that no registered route claims."""
    return (
        scope["method"] in ("GET", "HEAD")
        and not api_path(scope["path"])
        and all(route.matches(scope)[0] == Match.NONE for route in app.router.routes)
    )


def serve_web(app: FastAPI, root: Path) -> None:
    """Serve the built SPA, including its deep links, only where no route matched."""
    files = StaticFiles(directory=root)
    unmatched = app.router.default

    async def pages(scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD") or api_path(path):
            await unmatched(scope, receive, send)
        elif path.startswith("/assets/"):
            await files(scope, receive, send)
        else:
            await FileResponse(root / "index.html")(scope, receive, send)

    app.router.default = pages


def create_app(
    repository: Repository | None = None,
    supervisor: Supervisor | None = None,
    services: Services | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        repo = repository or await run_in_threadpool(Repository.open)
        runs = supervisor or Supervisor(repo)
        recovery = None
        try:
            await run_in_threadpool(repo.interrupt_active)
            app.state.repository = repo
            app.state.supervisor = runs
            app.state.services = services or Services(repo)
            recovery = asyncio.create_task(recover(repo))
            yield
        finally:
            if recovery:
                recovery.cancel()
            await run_in_threadpool(runs.close)
            if repository is None:
                repo.engine.dispose()

    async def recover(repo: Repository) -> None:
        while True:
            await asyncio.sleep(RECOVERY_SECONDS)
            with suppress(OperationalError, Missing):
                await run_in_threadpool(repo.interrupt_active)

    app = FastAPI(title="API Sentinel", version=CONTRACT_VERSION, lifespan=lifespan)
    web = Path(os.getenv("API_SENTINEL_WEB_DIR") or "")
    serves_web = bool(os.getenv("API_SENTINEL_WEB_DIR")) and (web / "index.html").is_file()

    @app.middleware("http")
    async def access(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # A browser adds Origin to every cross-site write. Without this check any page could
        # start a run or delete data on a local server that needs no token.
        origin = request.headers.get("origin")
        if (
            request.method not in READS
            and origin is not None
            and not trusted_origin(origin, request.headers.get("host", ""))
        ):
            return JSONResponse(
                status_code=403, content={"detail": "Requests from other sites are refused"}
            )
        address = request.scope.get("server")
        token = os.getenv("API_SENTINEL_TOKEN")
        try:
            host = urlsplit("//" + request.headers.get("host", "")).hostname
        except ValueError:
            host = None
        # A browser cannot send a token when it loads a page. The build holds no user data,
        # and the dashboard asks for the token before it calls the API.
        public = token and serves_web and dashboard_request(app, request.scope)
        if not public and (
            token
            or not is_loopback_host(host or "")
            or (address and not is_loopback_host(address[0]))
        ):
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
        allow_origins=[DEV_ORIGIN],
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["Authorization", "Last-Event-ID"],
    )
    app.include_router(router, prefix="/api/v1")
    app.include_router(sse.router, prefix="/api/v1")
    if serves_web:
        serve_web(app, web)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = [
            {"type": "invalid_request", "loc": loc, "msg": message}
            for loc, message in explain_invalid(exc.errors())
        ]
        return JSONResponse(
            status_code=422,
            content={
                "detail": detail
                or [{"type": "invalid_request", "loc": ["request"], "msg": "Invalid request data"}]
            },
        )

    @app.exception_handler(Missing)
    @app.exception_handler(Conflict)
    @app.exception_handler(InvalidSpec)
    @app.exception_handler(DiffError)
    @app.exception_handler(WeakCredential)
    async def domain_error(request: Request, exc: Exception) -> JSONResponse:
        statuses = {
            Missing: 404,
            Conflict: 409,
            InvalidSpec: 422,
            DiffError: 422,
            WeakCredential: 422,
        }
        return JSONResponse(
            status_code=statuses[type(exc)], content={"detail": clean_text(str(exc))}
        )

    return app


app = create_app()
