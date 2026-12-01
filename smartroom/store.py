import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from pymongo import ASCENDING, MongoClient
from pymongo.errors import BulkWriteError, DuplicateKeyError

SLOT = timedelta(minutes=30)
ROOMS = {
    "hayden-team-a": ("Hayden Library", "Team Room A", 8),
    "hayden-focus": ("Hayden Library", "Focus Room", 2),
    "noble-study": ("Noble Library", "Study Room", 4),
    "noble-collab": ("Noble Library", "Collaboration Room", 10),
    "design-studio": ("Design Library", "Studio Room", 6),
    "west-quiet": ("Fletcher Library", "Quiet Room", 4),
    "hayden-team-b": ("Hayden Library", "Team Room B", 8),
    "design-seminar": ("Design Library", "Seminar Room", 8),
    "music-practice": ("Music Library", "Practice Room", 2),
    "poly-study": ("Polytechnic Library", "Study Room", 6),
}


class BookingConflict(Exception):
    pass


class BookingStore:
    def __init__(self, client=None, database=None):
        self.client = client if client is not None else MongoClient(
            os.getenv("MONGO_URL", "mongodb://localhost:27017/?replicaSet=rs0"),
            tz_aware=True, serverSelectionTimeoutMS=3000,
        )
        self.db = self.client[database or os.getenv("MONGO_DATABASE", "smartroom")]

    def initialize(self):
        # Creating these collections before the first transaction also makes
        # the availability index available for the first request.
        self.db.bookings.create_index("start")
        self.db.claims.create_index(
            [("room_id", ASCENDING), ("start", ASCENDING)], name="room_start"
        )

    def availability(self, room_id, start, end):
        cursor = self.db.claims.find(
            {"room_id": room_id, "start": {"$gte": start, "$lt": end}}, {"_id": 0, "start": 1}
        ).sort("start", ASCENDING)
        return [row["start"] for row in cursor]

    def book(self, room_id, start, slots):
        booking_id = uuid4().hex
        booking = {
            "_id": booking_id, "room_id": room_id, "start": start,
            "end": start + slots * SLOT, "created_at": datetime.now(timezone.utc),
        }
        claims = []
        for index in range(slots):
            slot_start = start + index * SLOT
            claims.append({
                "_id": f"{room_id}/{int(slot_start.timestamp())}",
                "room_id": room_id, "start": slot_start, "booking_id": booking_id,
            })

        def commit(session):
            self.db.claims.insert_many(claims, session=session)
            self.db.bookings.insert_one(booking, session=session)

        try:
            with self.client.start_session() as session:
                session.with_transaction(commit)
        except DuplicateKeyError as error:
            raise BookingConflict from error
        # PyMongo reports an insert_many duplicate as BulkWriteError.
        except BulkWriteError as error:
            if any(
                item.get("code") == 11000 for item in error.details.get("writeErrors", [])
            ):
                raise BookingConflict from error
            raise
        return {"id": booking_id, "room_id": room_id, "start": start, "end": booking["end"]}
