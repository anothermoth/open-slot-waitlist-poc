"""Automated waitlist: offer a few best-fit patients when a slot opens, book the first confirm back into the EHR."""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any

from .ehr import EHRError, MockEHR

OFFER_BATCH_SIZE = 2
OFFER_TTL = timedelta(hours=2)
ISO = "%Y-%m-%dT%H:%M:%S"


def _now(now: datetime | None) -> datetime:
    return now or datetime(2026, 12, 7, 16, 0, 0)


def _fmt(dt: datetime) -> str:
    return dt.strftime(ISO)


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


class WaitlistError(Exception):
    pass


class WaitlistService:
    def __init__(self, conn: sqlite3.Connection, ehr: MockEHR | None = None):
        self.conn = conn
        self.ehr = ehr or MockEHR(conn)

    def add(
        self,
        *,
        patient_id: str,
        visit_type_id: str,
        window_start: str,
        window_end: str,
        provider_id: str | None = None,
        priority: int = 0,
        now: datetime | None = None,
        waitlist_id: str | None = None,
    ) -> dict[str, Any]:
        wid = waitlist_id or f"wl-{uuid.uuid4().hex[:8]}"
        self.conn.execute(
            "INSERT INTO waitlist(id, patient_id, provider_id, visit_type_id, window_start, window_end, priority, created_at, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active')",
            (wid, patient_id, provider_id, visit_type_id, window_start, window_end, priority, _fmt(_now(now))),
        )
        self.conn.commit()
        return dict(self.conn.execute("SELECT * FROM waitlist WHERE id = ?", (wid,)).fetchone())

    def cancel_and_offer(
        self,
        appointment_id: str,
        *,
        batch_size: int = OFFER_BATCH_SIZE,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        cancelled = self.ehr.cancel(appointment_id)
        return self._issue_batch(cancelled, batch=1, batch_size=batch_size, now=now)

    def confirm(self, offer_id: str, *, now: datetime | None = None) -> dict[str, Any]:
        current = _now(now)
        offer = self._get_offer(offer_id)
        if offer["status"] == "accepted":
            booked_id = f"appt-from-{offer_id}"
            return self.ehr.get_appointment(booked_id)
        if offer["status"] != "pending":
            raise WaitlistError(f"offer is {offer['status']}")
        if _parse(offer["expires_at"]) <= current:
            self._expire_offer(offer_id)
            raise WaitlistError("offer has expired")

        booked_id = f"appt-from-{offer_id}"
        try:
            booked = self.ehr.book(
                appointment_id=booked_id,
                patient_id=offer["patient_id"],
                provider_id=offer["provider_id"],
                visit_type_id=offer["visit_type_id"],
                start=offer["start"],
                end=offer["end"],
                source="waitlist",
            )
        except EHRError as exc:
            raise WaitlistError(str(exc)) from exc

        self.conn.execute("UPDATE offers SET status = 'accepted' WHERE id = ?", (offer_id,))
        self.conn.execute(
            "UPDATE waitlist SET status = 'booked' WHERE id = ?",
            (offer["waitlist_id"],),
        )
        self.conn.execute(
            "UPDATE offers SET status = 'superseded' WHERE cancelled_appointment_id = ? AND status = 'pending'",
            (offer["cancelled_appointment_id"],),
        )
        self.conn.commit()
        return booked

    def decline(self, offer_id: str, *, now: datetime | None = None, batch_size: int = OFFER_BATCH_SIZE) -> list[dict[str, Any]]:
        offer = self._get_offer(offer_id)
        if offer["status"] != "pending":
            raise WaitlistError(f"offer is {offer['status']}")
        self.conn.execute("UPDATE offers SET status = 'declined' WHERE id = ?", (offer_id,))
        self.conn.commit()
        return self._maybe_next_batch(offer["cancelled_appointment_id"], now=now, batch_size=batch_size)

    def expire_due(self, *, now: datetime | None = None, batch_size: int = OFFER_BATCH_SIZE) -> list[dict[str, Any]]:
        current = _fmt(_now(now))
        due = self.conn.execute(
            "SELECT * FROM offers WHERE status = 'pending' AND expires_at <= ?",
            (current,),
        ).fetchall()
        opened: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row in due:
            self._expire_offer(row["id"])
            key = row["cancelled_appointment_id"]
            if key not in seen:
                seen.add(key)
                opened.extend(self._maybe_next_batch(key, now=now, batch_size=batch_size))
        return opened

    def snapshot(self) -> dict[str, Any]:
        def rows(sql: str) -> list[dict[str, Any]]:
            return [dict(r) for r in self.conn.execute(sql).fetchall()]

        return {
            "schedule": self.ehr.schedule(),
            "waitlist": rows(
                """
                SELECT w.*, p.name AS patient_name, pr.name AS provider_name, v.name AS visit_type_name
                FROM waitlist w
                JOIN patients p ON p.id = w.patient_id
                JOIN visit_types v ON v.id = w.visit_type_id
                LEFT JOIN providers pr ON pr.id = w.provider_id
                ORDER BY w.status, w.priority DESC, w.created_at
                """
            ),
            "offers": rows(
                """
                SELECT o.*, p.name AS patient_name, pr.name AS provider_name, v.name AS visit_type_name
                FROM offers o
                JOIN patients p ON p.id = o.patient_id
                JOIN providers pr ON pr.id = o.provider_id
                JOIN visit_types v ON v.id = o.visit_type_id
                ORDER BY o.created_at DESC, o.id
                """
            ),
        }

    def _get_offer(self, offer_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchone()
        if not row:
            raise WaitlistError(f"offer not found: {offer_id}")
        return dict(row)

    def _expire_offer(self, offer_id: str) -> None:
        self.conn.execute(
            "UPDATE offers SET status = 'expired' WHERE id = ? AND status = 'pending'",
            (offer_id,),
        )
        self.conn.commit()

    def _maybe_next_batch(
        self,
        cancelled_appointment_id: str,
        *,
        now: datetime | None,
        batch_size: int,
    ) -> list[dict[str, Any]]:
        pending = self.conn.execute(
            "SELECT COUNT(*) AS n FROM offers WHERE cancelled_appointment_id = ? AND status = 'pending'",
            (cancelled_appointment_id,),
        ).fetchone()["n"]
        if pending:
            return []
        booked = self.conn.execute(
            "SELECT 1 FROM offers WHERE cancelled_appointment_id = ? AND status = 'accepted'",
            (cancelled_appointment_id,),
        ).fetchone()
        if booked:
            return []
        last = self.conn.execute(
            "SELECT COALESCE(MAX(batch), 0) AS b FROM offers WHERE cancelled_appointment_id = ?",
            (cancelled_appointment_id,),
        ).fetchone()["b"]
        cancelled = self.ehr.get_appointment(cancelled_appointment_id)
        return self._issue_batch(cancelled, batch=last + 1, batch_size=batch_size, now=now)

    def _issue_batch(
        self,
        cancelled: dict[str, Any],
        *,
        batch: int,
        batch_size: int,
        now: datetime | None,
    ) -> list[dict[str, Any]]:
        current = _now(now)
        candidates = self.conn.execute(
            """
            SELECT w.*
            FROM waitlist w
            WHERE w.status = 'active'
              AND w.visit_type_id = :visit_type_id
              AND (w.provider_id IS NULL OR w.provider_id = :provider_id)
              AND w.window_start <= :start
              AND w.window_end >= :end
              AND w.patient_id != :cancelled_patient
              AND NOT EXISTS (
                    SELECT 1 FROM appointments a
                    WHERE a.patient_id = w.patient_id
                      AND a.status = 'booked'
                      AND a.start < :end
                      AND a.end > :start
              )
              AND NOT EXISTS (
                    SELECT 1 FROM offers o
                    WHERE o.waitlist_id = w.id
                      AND o.cancelled_appointment_id = :cancelled_id
              )
            ORDER BY w.priority DESC, w.created_at ASC, w.id ASC
            LIMIT :limit
            """,
            {
                "visit_type_id": cancelled["visit_type_id"],
                "provider_id": cancelled["provider_id"],
                "start": cancelled["start"],
                "end": cancelled["end"],
                "cancelled_patient": cancelled["patient_id"],
                "cancelled_id": cancelled["id"],
                "limit": batch_size,
            },
        ).fetchall()

        offers: list[dict[str, Any]] = []
        expires = _fmt(current + OFFER_TTL)
        created = _fmt(current)
        for row in candidates:
            oid = f"off-{uuid.uuid4().hex[:8]}"
            self.conn.execute(
                "INSERT INTO offers(id, waitlist_id, cancelled_appointment_id, patient_id, provider_id, visit_type_id, "
                "start, end, batch, status, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                (
                    oid,
                    row["id"],
                    cancelled["id"],
                    row["patient_id"],
                    cancelled["provider_id"],
                    cancelled["visit_type_id"],
                    cancelled["start"],
                    cancelled["end"],
                    batch,
                    created,
                    expires,
                ),
            )
            offers.append(dict(self.conn.execute("SELECT * FROM offers WHERE id = ?", (oid,)).fetchone()))
        self.conn.commit()
        return offers
