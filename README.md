# Open Slot

An offline waitlist for a dental or medical practice. When a booked appointment is cancelled, the engine offers that opening to patients who fit the slot, and the first confirm is written back into a mock EHR schedule.

Python 3 (standard library), SQLite, and a small JavaScript dashboard. Runs with no paid APIs and no network.

## What it does

- The practice schedule is the source of truth. Cancels and bookings go through an EHR adapter, not a shadow calendar.
- Matching uses visit type, an optional preferred provider, the patient's appointment window, and whether they already have a visit at that time.
- Priority is staff-set first, then time on the list. Offers go out in small batches (default 2), not to the whole list at once.
- First confirm wins. Other open offers for the same slot are superseded. A second confirm cannot double-book. Confirming an already-accepted offer is idempotent.
- If a batch is declined or expires, the next eligible patient is offered.

The demo uses a fictional practice ("Cedar Dermatology"). No real patient data.

## How to run

```bash
python3 -m unittest discover -s tests -v
python3 server.py          # optional: --port 8765 --reset
```

Then open http://127.0.0.1:8765. Cancel Dr. Lee's 9:00 follow-up, confirm Ava, and the new appointment shows up on the schedule with source `waitlist`.

Python 3.10+. SQLite stands in for Postgres so the demo runs fully offline. The unique booked-slot index is the same idea you would enforce in Postgres.

## Layout

- `waitlist/db.py` — schema and demo seed
- `waitlist/ehr.py` — mock EHR adapter
- `waitlist/engine.py` — waitlist matching, offers, confirm, decline, and expiry
- `server.py` and `static/` — local dashboard
- `tests/test_engine.py` — core cases
