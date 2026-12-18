from collections.abc import AsyncIterator

from fastapi import APIRouter, Header
from fastapi.responses import StreamingResponse

from api_sentinel.contracts.results import Event
from api_sentinel.security.redact import redact
from tests.fixtures.mock_data import events

router = APIRouter()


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
async def stream(run_id: str, last_event_id: int = Header(default=0, ge=0)) -> StreamingResponse:
    async def frames() -> AsyncIterator[str]:
        for item in events:
            if item.seq > last_event_id:
                event: Event = item.model_copy(
                    update={"run_id": run_id, "payload": redact(item.payload)}
                )
                yield f"id: {event.seq}\nevent: {event.type}\ndata: {event.model_dump_json()}\n\n"

    return StreamingResponse(frames(), media_type="text/event-stream")
