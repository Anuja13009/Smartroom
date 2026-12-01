import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import statistics
import time
from uuid import uuid4

from smartroom.store import ROOMS, SLOT, BookingStore


def benchmark(days, requests, workers, trials):
    store = BookingStore(database=f"smartroom_benchmark_{uuid4().hex}")
    start = datetime(2030, 1, 1, 15, tzinfo=timezone.utc)
    store.initialize()
    try:
        cases = [(room, start + index * SLOT) for room in ROOMS for index in range(20)]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            start_at = time.perf_counter()
            list(pool.map(lambda case: store.book(*case, slots=1), cases))
            booking_seconds = time.perf_counter() - start_at
        for offset in range(1, days):
            day = start + timedelta(days=offset)
            store.db.claims.insert_many([
                {"room_id": room, "start": day + index * SLOT}
                for room in ROOMS for index in range(20)
            ])

        def measure(indexed):
            def find(index):
                day = start + timedelta(days=index % days)
                room = tuple(ROOMS)[index % len(ROOMS)]
                matches = store.db.claims.find({
                    "room_id": room, "start": {"$gte": day, "$lt": day + timedelta(hours=12)}
                }, {"_id": 0, "start": 1}).sort("start").hint(
                    "room_start" if indexed else [("$natural", 1)]
                )
                if len(list(matches)) != 20:
                    raise RuntimeError("Unexpected number of rows in benchmark")
            begin = time.perf_counter()
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(find, range(requests)))
            return requests / (time.perf_counter() - begin)

        samples = {False: [], True: []}
        for trial in range(trials):
            for indexed in ((False, True) if trial % 2 == 0 else (True, False)):
                samples[indexed].append(measure(indexed))
        baseline, indexed = (statistics.median(samples[key]) for key in (False, True))
        return {
            "synthetic_bookings_committed": store.db.bookings.count_documents({}),
            "booking_seconds": round(booking_seconds, 3),
            "availability_rows": store.db.claims.count_documents({}),
            "requests_per_trial": requests,
            "concurrent_clients": workers,
            "trials": trials,
            "median_collection_scan_queries_per_second": round(baseline, 2),
            "median_indexed_queries_per_second": round(indexed, 2),
            "throughput_change_pct": round(100 * (indexed / baseline - 1), 2),
        }
    finally:
        store.client.drop_database(store.db.name)
        store.client.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=100)
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if min(vars(args).values()) < 1:
        parser.error("All options must be positive.")
    print(json.dumps(benchmark(args.days, args.requests, args.workers, args.trials), indent=2))


if __name__ == "__main__":
    main()
