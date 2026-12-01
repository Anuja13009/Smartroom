from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from pymongo.errors import PyMongoError

from smartroom.store import ROOMS, SLOT, BookingConflict, BookingStore

PHOENIX = ZoneInfo("America/Phoenix")


class Reservation(BaseModel):
    room_id: str
    start: datetime
    slots: int = Field(default=1, ge=1, le=4)


def window(day):
    first = datetime.combine(day, time(8), PHOENIX)
    last = datetime.combine(day, time(20), PHOENIX)
    return first.astimezone(timezone.utc), last.astimezone(timezone.utc)


def validate_booking(reservation, now):
    if reservation.room_id not in ROOMS:
        raise HTTPException(404, "Room does not exist.")
    if reservation.start.tzinfo is None:
        raise HTTPException(422, "Use a timestamp with a UTC offset.")
    start = reservation.start.astimezone(timezone.utc)
    if start.minute not in (0, 30) or start.second or start.microsecond:
        raise HTTPException(422, "Bookings start on a 30-minute boundary.")
    day = start.astimezone(PHOENIX).date()
    first, last = window(day)
    within_horizon = now <= start <= now + timedelta(days=30)
    if not within_horizon or start < first or start + reservation.slots * SLOT > last:
        raise HTTPException(422, "Choose an upcoming slot within 30 days, between 8 AM and 8 PM Phoenix time.")
    return start


def create_app(store_factory=BookingStore):
    @asynccontextmanager
    async def lifespan(app):
        app.state.bookings = store_factory()
        try:
            app.state.bookings.initialize()
            yield
        finally:
            app.state.bookings.client.close()

    app = FastAPI(title="SmartRoom", lifespan=lifespan)

    @app.exception_handler(PyMongoError)
    async def database_error(_request, _error):
        return JSONResponse(status_code=503, content={"detail": "Booking storage is temporarily unavailable."})

    @app.get("/", include_in_schema=False)
    def interface():
        return FileResponse(Path(__file__).resolve().parents[1] / "static/index.html")

    @app.get("/api/rooms")
    def rooms():
        return [{"id": key, "location": location, "name": name, "capacity": size}
                for key, (location, name, size) in ROOMS.items()]

    @app.get("/api/rooms/{room_id}/availability")
    def availability(room_id: str, day: date, request: Request):
        if room_id not in ROOMS:
            raise HTTPException(404, "Room does not exist.")
        first, last = window(day)
        booked = set(request.app.state.bookings.availability(room_id, first, last))
        now = datetime.now(timezone.utc)
        slots = [first + index * SLOT for index in range((last - first) // SLOT)]
        horizon = now + timedelta(days=30)
        return {"slots": [{"start": slot, "available": now <= slot <= horizon and slot not in booked}
                          for slot in slots]}

    @app.post("/api/bookings", status_code=201)
    def book(reservation: Reservation, request: Request):
        start = validate_booking(reservation, datetime.now(timezone.utc))
        try:
            return request.app.state.bookings.book(reservation.room_id, start, reservation.slots)
        except BookingConflict as error:
            raise HTTPException(409, "One or more of those slots were just booked. Choose another time.") from error

    return app


app = create_app()
