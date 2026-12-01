from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient

from smartroom.api import PHOENIX, create_app, window
from smartroom.store import BookingStore

ROOM = "hayden-team-a"


@pytest.fixture
def client():
    url = os.getenv("MONGO_URL")
    if not url:
        pytest.skip("Set MONGO_URL for real MongoDB transaction tests.")
    database = f"smartroom_test_{uuid4().hex}"
    store = BookingStore(database=database)
    try:
        with TestClient(create_app(lambda: store)) as client:
            yield client, store
    finally:
        with MongoClient(url) as admin:
            admin.drop_database(database)


def start_time():
    tomorrow = datetime.now(PHOENIX).date() + timedelta(days=1)
    return window(tomorrow)[0]


def request(client, start, slots=1):
    return client.post("/api/bookings", json={"room_id": ROOM, "start": start.isoformat(), "slots": slots})


def test_simultaneous_requests_have_one_winner(client):
    api, store = client
    start = start_time()
    ready = Barrier(12)

    def reserve(_):
        ready.wait(timeout=10)
        return request(api, start, 2).status_code

    with ThreadPoolExecutor(max_workers=12) as pool:
        statuses = list(pool.map(reserve, range(12)))
    assert sorted(statuses) == [201] + [409] * 11
    assert store.db.bookings.count_documents({}) == 1
    assert store.db.claims.count_documents({}) == 2


def test_overlapping_booking_rolls_back_partial_claim(client):
    api, store = client
    start = start_time()
    assert request(api, start + timedelta(minutes=30)).status_code == 201
    assert request(api, start, 2).status_code == 409
    assert store.db.claims.count_documents({}) == 1
    assert request(api, start).status_code == 201
    day = start.astimezone(PHOENIX).date().isoformat()
    response = api.get(f"/api/rooms/{ROOM}/availability", params={"day": day})
    assert all(not slot["available"] for slot in response.json()["slots"][:2])


def test_frontend_and_invalid_time(client):
    api, _ = client
    assert api.get("/").status_code == 200
    assert len(api.get("/api/rooms").json()) == 10
    assert request(api, start_time() + timedelta(minutes=1)).status_code == 422
    assert request(api, datetime.now(timezone.utc) - timedelta(days=1)).status_code == 422
