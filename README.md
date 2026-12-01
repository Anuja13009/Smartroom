# SmartRoom · Concurrent Room Booking

A browser-based room reservation demo with a Python FastAPI backend and MongoDB. Browse sample study rooms, choose a reservation length, and book consecutive 30-minute slots in Phoenix time.

## Run locally

With Docker and the Compose plugin installed, run this from the project root.

```bash
docker compose up --build -d
```

Open [SmartRoom](http://localhost:8001) or [the API docs](http://localhost:8001/docs). Compose starts a one-node MongoDB replica set so booking transactions work locally.

## How concurrent bookings work

Each reservable half-hour has a deterministic MongoDB ID keyed by room and slot start. A transaction inserts every slot claim and the booking record. If another request has already claimed any part of that interval, the transaction rolls back and the API returns HTTP 409. Availability queries use a compound index on room and start time.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/rooms` | List sample rooms |
| `GET /api/rooms/{room_id}/availability?day=YYYY-MM-DD` | Read a Phoenix calendar day's slots |
| `POST /api/bookings` | Reserve up to four consecutive half-hours |

The browser demo uses a sample room catalog and stores reservations in the local database. No campus credentials are required.

## Measure concurrency and index throughput

```bash
docker compose exec app python -m smartroom.benchmark --days 100 --requests 200 --workers 8 --trials 3
```

The benchmark creates 200 synthetic reservations for one day through the transactional booking service. It then compares concurrent availability queries using the compound index and a forced collection scan on the same dataset. Availability query throughput and booking volume measure different operations. In the local MongoDB 7 benchmark, the batch committed **200 synthetic reservations**. On 20,000 slot records, the indexed availability query handled **3,470.85 queries per second** versus **878.29** for a forced scan, roughly **3.95×** as many. See [measured results](benchmark-results.json).

## Tests

The MongoDB integration tests check that only one of 12 simultaneous requests for the same reservation succeeds, and that an overlapping reservation rolls back any partial claims. Run against a local MongoDB replica set or use the included GitHub Actions workflow.

```bash
python -m pip install -r requirements.txt pytest httpx
MONGO_URL='mongodb://localhost:27017/?replicaSet=rs0' python -m pytest -q
```
