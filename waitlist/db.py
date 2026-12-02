"""SQLite schema used as an offline stand-in for Postgres."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS visit_types (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    duration_min INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS patients (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

-- The mock EHR/PM schedule is the source of truth.
CREATE TABLE IF NOT EXISTS appointments (
    id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL REFERENCES patients(id),
    provider_id TEXT NOT NULL REFERENCES providers(id),
    visit_type_id TEXT NOT NULL REFERENCES visit_types(id),
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('booked', 'cancelled', 'completed')),
    source TEXT NOT NULL DEFAULT 'ehr'
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_booked_slot
    ON appointments(provider_id, start) WHERE status = 'booked';

CREATE TABLE IF NOT EXISTS waitlist (
    id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL REFERENCES patients(id),
    provider_id TEXT REFERENCES providers(id),
    visit_type_id TEXT NOT NULL REFERENCES visit_types(id),
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'booked', 'withdrawn'))
);

CREATE TABLE IF NOT EXISTS offers (
    id TEXT PRIMARY KEY,
    waitlist_id TEXT NOT NULL REFERENCES waitlist(id),
    cancelled_appointment_id TEXT NOT NULL REFERENCES appointments(id),
    patient_id TEXT NOT NULL REFERENCES patients(id),
    provider_id TEXT NOT NULL,
    visit_type_id TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    batch INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'declined', 'expired', 'superseded')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
"""

def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()

def seed_demo(conn: sqlite3.Connection) -> None:
    """Fictional dermatology practice used by the demo and tests."""
    init_db(conn)
    conn.executemany("INSERT OR REPLACE INTO providers(id, name) VALUES (?, ?)", [
        ("prov-lee", "Dr. Lee"),
        ("prov-nguyen", "Dr. Nguyen"),
    ])
    conn.executemany(
        "INSERT OR REPLACE INTO visit_types(id, name, duration_min) VALUES (?, ?, ?)",
        [
            ("vt-new", "New patient", 30),
            ("vt-followup", "Follow-up", 15),
        ],
    )
    conn.executemany("INSERT OR REPLACE INTO patients(id, name) VALUES (?, ?)", [
        ("pat-ava", "Ava Patel"),
        ("pat-marcus", "Marcus Chen"),
        ("pat-sofia", "Sofia Ramirez"),
        ("pat-jordan", "Jordan Blake"),
        ("pat-riley", "Riley Thompson"),
    ])
    # Tuesday book of appointments; one later follow-up will be cancelled in the demo.
    appts = [
        ("appt-lee-0900", "pat-jordan", "prov-lee", "vt-followup", "2026-12-08T09:00:00", "2026-12-08T09:15:00", "booked"),
        ("appt-lee-0915", "pat-riley", "prov-lee", "vt-followup", "2026-12-08T09:15:00", "2026-12-08T09:30:00", "booked"),
        ("appt-lee-1400", "pat-jordan", "prov-lee", "vt-new", "2026-12-15T14:00:00", "2026-12-15T14:30:00", "booked"),
        ("appt-nguyen-1000", "pat-riley", "prov-nguyen", "vt-followup", "2026-12-08T10:00:00", "2026-12-08T10:15:00", "booked"),
    ]
    conn.executemany(
        "INSERT OR REPLACE INTO appointments(id, patient_id, provider_id, visit_type_id, start, end, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        appts,
    )
    wait = [
        # Ava has been waiting longest for a Lee follow-up.
        ("wl-ava", "pat-ava", "prov-lee", "vt-followup", "2026-12-07T00:00:00", "2026-12-12T23:59:59", 0, "2026-11-01T10:00:00", "active"),
        # Marcus is also a Lee follow-up, added later.
        ("wl-marcus", "pat-marcus", "prov-lee", "vt-followup", "2026-12-08T00:00:00", "2026-12-10T23:59:59", 0, "2026-11-20T10:00:00", "active"),
        # Sofia only wants Dr. Nguyen — should not be offered a Lee slot.
        ("wl-sofia", "pat-sofia", "prov-nguyen", "vt-followup", "2026-12-07T00:00:00", "2026-12-12T23:59:59", 10, "2026-10-01T10:00:00", "active"),
        # Riley is already booked in a nearby slot and is on the list for a new-patient visit only.
        ("wl-riley", "pat-riley", "prov-lee", "vt-new", "2026-12-07T00:00:00", "2026-12-12T23:59:59", 0, "2026-11-01T09:00:00", "active"),
    ]
    conn.executemany(
        "INSERT OR REPLACE INTO waitlist(id, patient_id, provider_id, visit_type_id, window_start, window_end, priority, created_at, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        wait,
    )
    conn.commit()
