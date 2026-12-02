"""Thin two-way adapter over the mock EHR/PM schedule."""
from __future__ import annotations

import sqlite3
from typing import Any


class EHRError(Exception):
    pass


class MockEHR:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def get_appointment(self, appointment_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM appointments WHERE id = ?", (appointment_id,)).fetchone()
        if not row:
            raise EHRError(f"appointment not found: {appointment_id}")
        return dict(row)

    def cancel(self, appointment_id: str) -> dict[str, Any]:
        appt = self.get_appointment(appointment_id)
        if appt["status"] != "booked":
            raise EHRError(f"cannot cancel appointment in status {appt['status']}")
        self.conn.execute("UPDATE appointments SET status = 'cancelled' WHERE id = ?", (appointment_id,))
        self.conn.commit()
        return self.get_appointment(appointment_id)

    def book(
        self,
        *,
        appointment_id: str,
        patient_id: str,
        provider_id: str,
        visit_type_id: str,
        start: str,
        end: str,
        source: str,
    ) -> dict[str, Any]:
        taken = self.conn.execute(
            "SELECT id FROM appointments WHERE provider_id = ? AND start = ? AND status = 'booked'",
            (provider_id, start),
        ).fetchone()
        if taken:
            raise EHRError("slot already booked")
        self.conn.execute(
            "INSERT INTO appointments(id, patient_id, provider_id, visit_type_id, start, end, status, source) "
            "VALUES (?, ?, ?, ?, ?, ?, 'booked', ?)",
            (appointment_id, patient_id, provider_id, visit_type_id, start, end, source),
        )
        self.conn.commit()
        return self.get_appointment(appointment_id)

    def schedule(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT a.*, p.name AS patient_name, pr.name AS provider_name, v.name AS visit_type_name
            FROM appointments a
            JOIN patients p ON p.id = a.patient_id
            JOIN providers pr ON pr.id = a.provider_id
            JOIN visit_types v ON v.id = a.visit_type_id
            ORDER BY a.start, pr.name
            """
        ).fetchall()
        return [dict(r) for r in rows]
