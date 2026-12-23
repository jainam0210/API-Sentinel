# Library room reservations API

This local service lists study rooms and manages room reservations. Each process
starts with two rooms, Maple and Willow, and an empty reservation calendar.
Reservations live in memory.

Run from the repository root.

```sh
uv sync
make demo-library PORT=8082
```

The service binds to 127.0.0.1. Check `GET /health` and fetch the
[OpenAPI contract](openapi.yaml) at `GET /openapi.yaml`.

Room IDs are `maple` and `willow`. Use ISO dates and local minutes since midnight.
The booking window is 08:00–21:00, and reservations last 15–180 minutes.

```sh
curl http://127.0.0.1:8082/rooms
curl -H 'Content-Type: application/json' \
  -d '{"room_id":"maple","day":"2030-05-18","start_minute":600,"duration_minutes":45}' \
  http://127.0.0.1:8082/reservations
curl 'http://127.0.0.1:8082/rooms/maple/schedule?day=2030-05-18'
```

Use the reservation ID from the create response to fetch, shorten, extend, or
cancel a reservation. A booking that overlaps an existing reservation returns
409. Schedule entries are ordered by start time, and availability reports the
total number of unreserved minutes for that room and day.
