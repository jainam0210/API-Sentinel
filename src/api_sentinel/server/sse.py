import asyncio
from collections.abc import AsyncIterator
from time import monotonic

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from api_sentinel.contracts.results import Event
from api_sentinel.server.dependencies import Repo
from api_sentinel.store.repo import Missing

router = APIRouter()
BATCH_SIZE = 250
POLL_SECONDS = 0.25
HEARTBEAT_SECONDS = 15


@router.get(
    "/runs/{run_id}/events",
    response_model=Event,
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
            "description": "SSE with one JSON Event per data field",
        }
    },
)
async def stream(
    run_id: str,
    request: Request,
    repo: Repo,
    last_event_id: int = Header(default=0, ge=0),
) -> StreamingResponse:
    initial = await run_in_threadpool(repo.events, run_id, last_event_id, limit=BATCH_SIZE)

    async def frames() -> AsyncIterator[str]:
        cursor = last_event_id
        batch, finished = initial
        heartbeat = monotonic() + HEARTBEAT_SECONDS
        while not await request.is_disconnected():
            for event in batch:
                cursor = event.seq
                yield f"id: {cursor}\nevent: {event.type}\ndata: {event.model_dump_json()}\n\n"
            if finished and len(batch) < BATCH_SIZE:
                return
            if len(batch) < BATCH_SIZE:
                if monotonic() >= heartbeat:
                    yield ": keepalive\n\n"
                    heartbeat = monotonic() + HEARTBEAT_SECONDS
                await asyncio.sleep(POLL_SECONDS)
            try:
                batch, finished = await run_in_threadpool(
                    repo.events, run_id, cursor, limit=BATCH_SIZE
                )
            except Missing:
                return

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
