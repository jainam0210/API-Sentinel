from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import sse
from .routes.mock import router

app = FastAPI(title="API Sentinel (mock)", version="1.0.0")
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
    # Input, custom error messages and even mapping keys can contain secrets.
    return JSONResponse(
        status_code=422,
        content={
            "detail": [
                {"type": "invalid_request", "loc": ["request"], "msg": "Invalid request data"}
            ]
        },
    )
