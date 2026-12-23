"""In-memory study-room booking service for the held-out dataset."""

import asyncio
import os
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from .defects import Defect, marker

RoomId = Literal["maple", "willow"]
Minute = Annotated[int, Field(ge=480, le=1260)]
Duration = Annotated[int, Field(ge=0, le=180)]
ROOMS = {
    "maple": {"id": "maple", "name": "Maple", "capacity": 6, "equipment": ["whiteboard"]},
    "willow": {"id": "willow", "name": "Willow", "capacity": 1, "equipment": []},
}
SPEC = Path(__file__).with_name("openapi.yaml")


def parse_day(value: object) -> date:
    if isinstance(value, str):
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    raise ValueError("Use an ISO calendar date in YYYY-MM-DD format")


CalendarDay = Annotated[date, BeforeValidator(parse_day)]


class Slot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    duration_minutes: Duration


class Booking(Slot):
    room_id: RoomId
    day: CalendarDay
    start_minute: Minute


def create_app(variant: str = "correct", *, markers: bool = True) -> FastAPI:
    if variant not in {"correct", "defective"}:
        raise ValueError("DEMO_VARIANT must be correct or defective")
    defective = variant == "defective"
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    reservations: dict[int, Booking] = {}
    lost_updates: set[int] = set()
    retained: set[int] = set()
    next_id = 1

    def headers(defect: Defect) -> dict[str, str]:
        return marker(defect, enabled=markers)

    def overlaps(booking: Booking, exclude: int | None = None) -> bool:
        return any(
            key != exclude
            and other.room_id == booking.room_id
            and other.day == booking.day
            and booking.start_minute < other.start_minute + other.duration_minutes
            and other.start_minute < booking.start_minute + booking.duration_minutes
            for key, other in reservations.items()
        )

    def record(key: int, booking: Booking) -> dict[str, object]:
        return {"id": key, **booking.model_dump(mode="json")}

    def problem(status: int, message: str) -> JSONResponse:
        return JSONResponse({"message": message}, status_code=status)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: object, _error: RequestValidationError) -> JSONResponse:
        return problem(400, "The request does not match the booking contract")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/openapi.yaml")
    def spec() -> FileResponse:
        return FileResponse(SPEC, media_type="application/yaml")

    @app.get("/rooms")
    def list_rooms() -> list[dict[str, object]]:
        return list(ROOMS.values())

    @app.get("/rooms/{room_id}")
    def get_room(room_id: RoomId) -> JSONResponse:
        room: dict[str, object] = ROOMS[room_id].copy()
        if defective and not room["equipment"]:
            del room["equipment"]
            return JSONResponse(room, headers=headers(Defect.MISSING_EQUIPMENT))
        if defective and room["capacity"] != 1:
            room["capacity"] = str(room["capacity"])
            return JSONResponse(room, headers=headers(Defect.STRING_CAPACITY))
        return JSONResponse(room)

    @app.get("/rooms/{room_id}/schedule")
    def schedule(room_id: RoomId, day: CalendarDay) -> Response:
        items = [
            record(key, booking)
            for key, booking in reservations.items()
            if booking.room_id == room_id and booking.day == day
        ]
        items.sort(key=lambda item: (item["start_minute"], item["id"]))
        if defective and not items:
            return PlainTextResponse("No reservations", headers=headers(Defect.EMPTY_SCHEDULE))
        return JSONResponse({"items": items})

    @app.get("/rooms/{room_id}/availability")
    async def availability(room_id: RoomId, day: CalendarDay) -> JSONResponse:
        occupied = {
            minute
            for booking in reservations.values()
            if booking.room_id == room_id and booking.day == day
            for minute in range(
                booking.start_minute, booking.start_minute + booking.duration_minutes
            )
        }
        response_headers = {}
        if defective and occupied:
            await asyncio.sleep(0.12)
            response_headers = headers(Defect.SLOW_AVAILABILITY)
        return JSONResponse({"available_minutes": 780 - len(occupied)}, headers=response_headers)

    @app.post("/reservations")
    def create_reservation(booking: Booking) -> JSONResponse:
        nonlocal next_id
        end = booking.start_minute + booking.duration_minutes
        if end > 1260 or (booking.duration_minutes < 15 and not defective):
            return problem(400, "Reservations must last at least 15 minutes and end by closing")
        conflict = overlaps(booking)
        if conflict and not defective:
            return problem(409, "Room is already reserved during that time")
        key = next_id
        next_id += 1
        if booking.duration_minutes < 15:
            return JSONResponse(record(key, booking), 201, headers=headers(Defect.SHORT_BOOKING))
        if conflict:
            return JSONResponse(record(key, booking), 201, headers=headers(Defect.DOUBLE_BOOKING))
        reservations[key] = booking
        return JSONResponse(record(key, booking), 201)

    @app.get("/reservations/{reservation_id}")
    def get_reservation(reservation_id: int) -> JSONResponse:
        if (booking := reservations.get(reservation_id)) is None:
            return problem(404, "Reservation not found")
        response_headers = {}
        if reservation_id in retained:
            response_headers = headers(Defect.CANCEL_NOT_SAVED)
        elif reservation_id in lost_updates:
            response_headers = headers(Defect.CHANGE_NOT_SAVED)
        return JSONResponse(record(reservation_id, booking), headers=response_headers)

    @app.patch("/reservations/{reservation_id}")
    def update_reservation(reservation_id: int, change: Slot) -> JSONResponse:
        if (booking := reservations.get(reservation_id)) is None:
            return problem(404, "Reservation not found")
        if change.duration_minutes < 15 or booking.start_minute + change.duration_minutes > 1260:
            return problem(400, "Reservations must last at least 15 minutes and end by closing")
        updated = booking.model_copy(update={"duration_minutes": change.duration_minutes})
        if overlaps(updated, exclude=reservation_id):
            return problem(409, "Room is already reserved during that time")
        if defective and updated.duration_minutes < booking.duration_minutes:
            lost_updates.add(reservation_id)
            return JSONResponse(
                record(reservation_id, updated), headers=headers(Defect.CHANGE_NOT_SAVED)
            )
        reservations[reservation_id] = updated
        lost_updates.discard(reservation_id)
        return JSONResponse(record(reservation_id, updated))

    @app.delete("/reservations/{reservation_id}")
    def cancel_reservation(reservation_id: int) -> Response:
        if reservation_id not in reservations:
            return problem(404, "Reservation not found")
        if defective and reservation_id not in retained:
            retained.add(reservation_id)
            return Response(status_code=204, headers=headers(Defect.CANCEL_NOT_SAVED))
        del reservations[reservation_id]
        retained.discard(reservation_id)
        lost_updates.discard(reservation_id)
        return Response(status_code=204)

    return app


app = create_app(os.getenv("DEMO_VARIANT", "correct"), markers=os.getenv("DEMO_MARKERS") != "off")
