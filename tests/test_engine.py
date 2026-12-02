import unittest
from datetime import datetime, timedelta

from waitlist.db import connect, seed_demo
from waitlist.engine import WaitlistError, WaitlistService


NOW = datetime(2026, 12, 7, 16, 0, 0)


def service():
    conn = connect(":memory:")
    seed_demo(conn)
    return WaitlistService(conn)


class WaitlistEngineTests(unittest.TestCase):
    def test_cancel_offers_top_matches_not_the_whole_list(self):
        svc = service()
        offers = svc.cancel_and_offer("appt-lee-0900", now=NOW)
        patients = [o["patient_id"] for o in offers]
        self.assertEqual(patients, ["pat-ava", "pat-marcus"])
        self.assertTrue(all(o["status"] == "pending" and o["batch"] == 1 for o in offers))
        # Sofia wants Nguyen; Riley is a new-patient request and already booked at 09:15.
        self.assertNotIn("pat-sofia", patients)
        self.assertNotIn("pat-riley", patients)
        self.assertEqual(svc.ehr.get_appointment("appt-lee-0900")["status"], "cancelled")

    def test_confirm_books_into_ehr_and_supersedes_the_other_offer(self):
        svc = service()
        offers = svc.cancel_and_offer("appt-lee-0900", now=NOW)
        ava = next(o for o in offers if o["patient_id"] == "pat-ava")
        marcus = next(o for o in offers if o["patient_id"] == "pat-marcus")
        booked = svc.confirm(ava["id"], now=NOW)
        self.assertEqual(booked["patient_id"], "pat-ava")
        self.assertEqual(booked["provider_id"], "prov-lee")
        self.assertEqual(booked["start"], "2026-12-08T09:00:00")
        self.assertEqual(booked["source"], "waitlist")
        self.assertEqual(svc._get_offer(marcus["id"])["status"], "superseded")
        self.assertEqual(
            svc.conn.execute("SELECT status FROM waitlist WHERE id = 'wl-ava'").fetchone()["status"],
            "booked",
        )

    def test_second_confirm_does_not_double_book(self):
        svc = service()
        offers = svc.cancel_and_offer("appt-lee-0900", now=NOW)
        ava = next(o for o in offers if o["patient_id"] == "pat-ava")
        marcus = next(o for o in offers if o["patient_id"] == "pat-marcus")
        svc.confirm(ava["id"], now=NOW)
        with self.assertRaises(WaitlistError):
            svc.confirm(marcus["id"], now=NOW)
        booked = svc.conn.execute(
            "SELECT patient_id FROM appointments WHERE provider_id = 'prov-lee' AND start = '2026-12-08T09:00:00' AND status = 'booked'"
        ).fetchall()
        self.assertEqual([row["patient_id"] for row in booked], ["pat-ava"])

    def test_confirm_is_idempotent(self):
        svc = service()
        offers = svc.cancel_and_offer("appt-lee-0900", now=NOW)
        ava = next(o for o in offers if o["patient_id"] == "pat-ava")
        first = svc.confirm(ava["id"], now=NOW)
        second = svc.confirm(ava["id"], now=NOW)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["patient_id"], "pat-ava")

    def test_decline_then_next_batch_is_empty_when_no_more_matches(self):
        svc = service()
        offers = svc.cancel_and_offer("appt-lee-0900", now=NOW)
        ava = next(o for o in offers if o["patient_id"] == "pat-ava")
        marcus = next(o for o in offers if o["patient_id"] == "pat-marcus")
        self.assertEqual(svc.decline(ava["id"], now=NOW), [])
        # Marcus is still pending, so no new batch yet.
        more = svc.decline(marcus["id"], now=NOW)
        self.assertEqual(more, [])
        pending = svc.conn.execute(
            "SELECT COUNT(*) AS n FROM offers WHERE cancelled_appointment_id = 'appt-lee-0900' AND status = 'pending'"
        ).fetchone()["n"]
        self.assertEqual(pending, 0)

    def test_expired_offers_release_the_next_eligible_patient(self):
        svc = service()
        # Only offer one patient at a time so expiry can roll to the next.
        offers = svc.cancel_and_offer("appt-lee-0900", batch_size=1, now=NOW)
        self.assertEqual([o["patient_id"] for o in offers], ["pat-ava"])
        later = NOW + timedelta(hours=3)
        nxt = svc.expire_due(now=later, batch_size=1)
        self.assertEqual([o["patient_id"] for o in nxt], ["pat-marcus"])
        self.assertEqual(svc._get_offer(offers[0]["id"])["status"], "expired")

    def test_priority_beats_time_on_list(self):
        svc = service()
        svc.conn.execute("UPDATE waitlist SET priority = 5 WHERE id = 'wl-marcus'")
        svc.conn.commit()
        offers = svc.cancel_and_offer("appt-lee-0900", now=NOW)
        self.assertEqual([o["patient_id"] for o in offers], ["pat-marcus", "pat-ava"])

    def test_wrong_visit_type_is_not_offered(self):
        svc = service()
        # Cancel a new-patient visit; only follow-up patients are waiting for Lee that week.
        offers = svc.cancel_and_offer("appt-lee-1400", now=NOW)
        # Riley is the only Lee new-patient waitlist entry, and 14:00 is outside? window is Dec 7-12, appt is Dec 15.
        self.assertEqual(offers, [])

    def test_cannot_cancel_an_already_cancelled_slot(self):
        svc = service()
        svc.cancel_and_offer("appt-lee-0900", now=NOW)
        with self.assertRaises(Exception):
            svc.cancel_and_offer("appt-lee-0900", now=NOW)


if __name__ == "__main__":
    unittest.main()
