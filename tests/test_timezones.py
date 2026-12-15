"""Check real instants, calendar-only dates and the precedence of date evidence."""
from datetime import datetime, timedelta, timezone
import unittest

from app.services.deadlines import annotate_dates, infer_milestones, validate_milestones


BEIJING = timezone(timedelta(hours=8))
BEFORE = datetime(2026, 12, 16, 11, 29, tzinfo=BEIJING)
RECHECK = dict(status="open", deadline="2026-12-15", time="23:59", timezone="America/New_York")


def evaluate(text="", note="", now=BEFORE, **fields):
    job = dict(deadline_text=text, source_note=note, **fields)
    annotate_dates(job, now.astimezone(BEIJING).date(), now=now)
    return job


class ClockTests(unittest.TestCase):
    def test_est_in_note_clarifies_original_date_and_does_not_add_shanghai_date(self):
        note = "2026-11-01 示例复核。2027 秋季，12-15 23:59 EST 截止（上海 12-16 12:59）。"
        job = evaluate("2026-12-15", note)
        self.assertEqual((job["source_note"], job["deadline_text"]), (note, "2026-12-15"))
        self.assertEqual((job["due"], job["days"], job["multiple_dates"]), ("2026-12-15", 0, False))
        self.assertEqual(job["deadline_clock"], dict(local="2026-12-15 23:59", timezone="EST",
                                                    beijing="2026-12-16 12:59", remaining_hours=1.5, expired=False))
        self.assertEqual(job["deadline_nodes"][0]["time"], "23:59")
        for now in [BEFORE + timedelta(minutes=90), BEFORE + timedelta(minutes=91)]:
            expired = evaluate("2026-12-15", note, now.astimezone(timezone.utc))
            self.assertTrue(expired["deadline_clock"]["expired"])
            self.assertLess(expired["days"], 0)

    def test_calendar_days_and_yearless_reminders_do_not_acquire_clocks(self):
        for suffix in ["", " 23:59", " 23:59 CST", " 23:59 UTC+17", " 23:59 UTC + 2", " 23:59 Bad/Zone",
                       "（初审 12:00；校审 23:59 HKT）", " 12:00 GMT / 15:00 CET"]:
            with self.subTest(suffix=suffix):
                job = evaluate("2026-12-16" + suffix)
                self.assertEqual(job["days"], 0)
                self.assertIsNone(job["deadline_clock"])
        for text in ["12-15 23:59 EST", "12-15"]:
            job = evaluate(text, "12-15 23:59 EST 截止。")
            self.assertEqual(job["review_md"], "12-15")
            self.assertIsNone(job["due"])
            self.assertIsNone(job["deadline_clock"])
        job = evaluate("2026-12-15", "12-15 23:59 EST 截止时间待确认。")
        self.assertIsNone(job["deadline_clock"])

    def test_standalone_clock_note_only_clarifies_an_existing_application_date(self):
        note = "12 月 15 日 23:59 EST，上海 12 月 16 日 12:59。"
        job = evaluate("2026-12-15", note)
        self.assertEqual(job["deadline_clock"]["beijing"], "2026-12-16 12:59")
        self.assertEqual(evaluate(note=note)["deadline_nodes"], [])
        self.assertIsNone(evaluate("导师 2026-12-15", note)["deadline_clock"])
        self.assertIsNone(evaluate("2026-12-15", "12-15 23:59 EST 开会。")["deadline_clock"])

    def test_no_clock_transfer_across_conflicts_or_multiple_candidate_dates(self):
        for text, note in [
            ("2026-12-15", "12-15 23:59 EST 截止。12-15 19:00 EST 截止。"),
            ("2026-12-15 19:01", "12-15 23:59 EST 截止。"),
            ("2026-12-15\n2027-12-15", "12-15 23:59 EST 截止。"),
            ("2026-12-15（申请）", "12-15 23:59 EST 奖学金截止。"),
        ]:
            with self.subTest(text=text, note=note):
                self.assertIsNone(evaluate(text, note)["deadline_clock"])

    def test_manual_dates_roundtrip_and_override_recheck_and_original(self):
        manual = [dict(kind="申请", date="2027-07-01", note="手写待确认",
                       time="23:00", timezone="America/New_York"),
                  dict(kind="其他", date="", note="后续补充")]
        self.assertEqual(validate_milestones(manual), manual)
        job = evaluate("2026-12-10 15:00 CET", recheck=RECHECK, milestones=manual)
        self.assertEqual(job["deadline_nodes"], manual)
        self.assertEqual(job["deadline_clock"]["beijing"], "2027-07-02 11:00")
        self.assertEqual(infer_milestones(job)[0]["timezone"], "America/New_York")
        self.assertIsNone(evaluate("2026-12-10", recheck=RECHECK, milestones=[])["due"])
        self.assertEqual(validate_milestones([dict(kind="申请", date="12-15", time="", timezone="")]),
                         [dict(kind="申请", date="12-15", note="")])

    def test_open_recheck_only_replaces_application_auto_dates(self):
        text = "申请 2026-12-10 15:00 CET\n推荐信 2026-12-19"
        job = evaluate(text, recheck=RECHECK)
        self.assertEqual(job["deadline_clock"]["beijing"], "2026-12-16 12:59")
        self.assertEqual([n["kind"] for n in job["deadline_nodes"]], ["申请", "推荐信"])
        for change in [dict(status="unknown"), dict(status="closed"), dict(deadline="2026-02-31")]:
            job = evaluate(text, recheck={**RECHECK, **change})
            self.assertEqual(job["due"], "2026-12-10")
        job = evaluate(text, recheck=dict(status="open", deadline="2026-12-18"))
        self.assertEqual((job["due"], job["days"], job["deadline_clock"]), ("2026-12-18", 2, None))
        date_only = evaluate(text, recheck={**RECHECK, "timezone": ""})
        self.assertEqual((date_only["due"], date_only["deadline_clock"]), ("2026-12-15", None))
        rolling = evaluate("2026-12-10", recheck=dict(status="open", deadline="rolling"))
        self.assertIsNone(rolling["days"])
        self.assertIsNone(rolling["deadline_clock"])

    def test_elapsed_reference_and_auxiliary_nodes_do_not_override_application_rules(self):
        text = "申请 2026-12-15 23:59 EST\n推荐信 2026-12-16 10:00 GMT"
        now = BEFORE + timedelta(hours=2)
        missed = evaluate(text, now=now)
        self.assertEqual((missed["due_kind"], missed["days"]), ("申请", -1))
        sent = evaluate(text, now=now, application="已申请")
        self.assertEqual((sent["due_kind"], sent["days"]), ("推荐信", 0))
        for kind in ["导师", "奖学金", "推荐信"]:
            job = evaluate(f"{kind} 2026-12-16 03:00 UTC")
            self.assertIsNone(job["days"])
            self.assertTrue(job["review_date"])
            self.assertIsNone(job["deadline_clock"])

    def test_compare_by_instant_across_offsets_and_dst(self):
        job = evaluate("申请 2026-12-15 23:59 EST\n导师 2026-12-16 09:30 UTC+05:30")
        self.assertEqual((job["due_kind"], job["deadline_clock"]["beijing"]), ("导师", "2026-12-16 12:00"))
        job = evaluate("2027-07-01 17:00 (Europe/London)")
        self.assertEqual(job["deadline_clock"]["beijing"], "2027-07-02 00:00")
        job = evaluate("2026-12-17 01:00 UTC+14:00")
        self.assertEqual((job["due"], job["days"]), ("2026-12-17", 0))
        job = evaluate("2026-12-16 01:00 UTC-04:30")
        self.assertEqual(job["deadline_clock"]["beijing"], "2026-12-16 13:30")

    def test_invalid_incomplete_or_ambiguous_manual_clock_rejected(self):
        for day, hour, zone in [("", "12:00", "GMT"), ("12-01", "8:09", ""),
                                ("12-01", "", "EST"), ("12-01", "24:00", "UTC"),
                                ("12-01", "10:60", "UTC"), ("12-01", [], "UTC"),
                                ("12-01", "12:00", 8), ("12-01", "12:00", "UTC+14:30"),
                                ("12-01", "12:00", "Not/AZone"), ("12-01", "12:00", "CST"),
                                ("2027-03-14", "02:30", "America/New_York"),
                                ("2027-11-07", "01:30", "America/New_York")]:
            with self.subTest(day=day, hour=hour, zone=zone):
                with self.assertRaises(ValueError):
                    validate_milestones([dict(kind="申请", date=day, note="原文", time=hour, timezone=zone)])
