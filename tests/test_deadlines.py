"""Synthetic deadline examples with a fixed calendar date."""
from datetime import date
import unittest

from app.services.deadlines import validate_milestones
from app.services.ranking import annotate


TODAY = date(2026, 12, 14)


def evaluate(text="", note="", today=TODAY, manual=None, **values):
    job = dict(deadline_text=text, source_note=note, score=9, interest=8,
               milestones=manual, **values)
    annotate(job, (50, 30, 20), today)
    return job


def pairs(job):
    return [(n["kind"], n["date"]) for n in job["deadline_nodes"]]


class DeadlineTests(unittest.TestCase):
    def test_yearless_annual_date_is_only_a_reminder(self):
        for value in ("12月15日（秋季年度政策）", "12 月 15 日", "12-15", "12/15"):
            with self.subTest(value=value):
                job = evaluate(value)
                self.assertEqual(pairs(job), [("申请", "12-15")])
                self.assertTrue(job["review_date"])
                self.assertEqual((job["review_md"], job["review_days"]), ("12-15", 1))
                self.assertIsNone(job["due"])
                self.assertIsNone(job["days"])
                self.assertIsNone(job["priority"])

    def test_elapsed_supervisor_date_and_regular_application_without_year(self):
        job = evaluate("2026-12-01（导师）\n12-15（课程常规）",
                       deadline="2026-12-01", deadlines=["2026-12-01"])
        self.assertEqual(pairs(job), [("导师", "2026-12-01"), ("申请", "12-15")])
        self.assertTrue(job["multiple_dates"])
        self.assertEqual((job["review_days"], job["review_kind"]), (1, "申请"))
        self.assertIsNone(job["days"])
        self.assertIsNone(job["priority"])

    def test_funding_and_two_intakes_do_not_share_a_year(self):
        job = evaluate("Scholarship 2026-12-01（初审 12:00；校审 23:59 UTC）\n普通May2027：1/31；Sep2027：5/31",
                       "2026-12-01｜来源。2027 年 9 月普通批次 5 月 31 日截止。")
        self.assertEqual(pairs(job), [("奖学金", "2026-12-01"), ("申请", "01-31"), ("申请", "05-31")])
        self.assertEqual(job["review_md"], "01-31")
        self.assertEqual(job["review_days"], 48)
        self.assertIsNone(job["days"])

    def test_fee_and_complete_package(self):
        note = ("2026-12-07｜来源。2027 年 9 月入学。"
                "1 月 8 日先付申请费，1 月 15 日学院齐件（含推荐信）。")
        job = evaluate("2027-01-08", note)
        self.assertEqual(pairs(job), [("申请", "2027-01-08"), ("申请", "01-15")])
        self.assertIn("申请费", job["deadline_nodes"][0]["note"])
        self.assertIn("推荐信", job["deadline_nodes"][1]["note"])
        self.assertEqual((job["days"], job["review_days"]), (25, 32))
        self.assertEqual(job["due_kind"], "申请")
        self.assertEqual(job["source_note"], note)
        self.assertTrue(job["review_date"])
        self.assertIsNone(evaluate("2027-01-08", note, date(2027, 1, 9))["days"])

    def test_classify_same_day_scholarship_without_mistaking_results_for_deadlines(self):
        note = ("2026-12-14｜来源。12 月 18 日是 2027 年下一学期奖学金截止。"
                "预计 2 月 10 日起发结果，通常于 4 月 8 日前确定。")
        job = evaluate("2026-12-18", note)
        self.assertEqual(pairs(job), [("奖学金", "2026-12-18")])
        self.assertEqual(job["days"], 4)
        self.assertEqual(job["due_kind"], "奖学金")
        self.assertIsNone(evaluate("2026-12-18", note, date(2026, 12, 19))["days"])

    def test_no_false_expiration_for_auxiliary_or_pending_dates(self):
        for text in ["推荐信 2026-12-01", "2026-12-01 导师", "2026-12-01 奖学金",
                     "2026-12-01 校级成绩单", "2026-12-01；二轮日期待定",
                     "待核（线索为 2026-12-31）", "2026-12-31（待审核）", "12-31 待确认", "滚动受理", ""]:
            with self.subTest(text=text):
                job = evaluate(text)
                self.assertTrue(job["review_date"])
                self.assertIsNone(job["days"])
                self.assertIsNone(job["review_days"])
                self.assertIsNone(job["priority"])

    def test_conflicting_month_day_keeps_calendar_hint(self):
        self.assertEqual(evaluate("系页资助 1/15（冲突）")["review_md"], "01-15")

    def test_explicit_purpose_without_repeating_the_date(self):
        job = evaluate("2028-12-31", "日期为院奖网页截止，不能据此推定下一年仍有名额。")
        self.assertEqual(pairs(job), [("奖学金", "2028-12-31")])
        self.assertEqual(job["due_kind"], "奖学金")
        self.assertEqual(evaluate("2028-12-31", "院奖开放，申请名额待核。")["due_kind"], "申请")

    def test_eligibility_does_not_extend_formal_application(self):
        job = evaluate("2027-01-10", "最迟须在 2027 年 2 月 1 日完成入读博士所需的学位要求。",
                       date(2027, 1, 11))
        self.assertEqual(pairs(job), [("申请", "2027-01-10")])
        self.assertEqual(job["days"], -1)
        self.assertIsNone(job["priority"])

    def test_intake_window_is_not_a_deadline(self):
        window = "资格栏列 2027-08-01 至 2028-01-31 入学。"
        self.assertEqual(pairs(evaluate("2027-09-30", window)), [("申请", "2027-09-30")])
        self.assertEqual(pairs(evaluate(window)), [])

    def test_explicit_application_dates_and_legacy_fallback(self):
        job = evaluate("2026-12-01（资助优先）\n2027年 1 月 15 日 网申\n推荐信 2027/01/20")
        self.assertEqual((job["due_kind"], job["due"]), ("申请", "2027-01-15"))
        self.assertFalse(job["review_date"])
        self.assertIsNotNone(job["priority"])
        job = evaluate(deadlines=["2026-12-10", "2026-12-01"])
        self.assertEqual((job["due"], job["days"]), ("2026-12-10", -4))
        self.assertIsNone(job["priority"])

    def test_reference_alone_does_not_reopen_a_missed_application(self):
        text = "2026-12-01（2027主轮；非实验室专项）"
        for note in ["推荐信 12 月 16 日截止", "推荐信 2026-12-16 截止"]:
            missed = evaluate(text, note)
            self.assertEqual((missed["due_kind"], missed["days"]), ("申请", -13))
            self.assertIsNone(missed["priority"])
        sent = evaluate(text, "推荐信 2026-12-16 截止", application="已申请")
        self.assertEqual((sent["due_kind"], sent["days"]), ("推荐信", 2))

    def test_exclude_intake_log_and_local_time_conversions(self):
        job = evaluate("2026-12-18 23:59 GMT\n北京时间 12-19 07:59\n2027-08-01 开学",
                       "2026-12-07 上午复核｜已过截止。2027-09-01 入学。2027/28 学年。"
                       "2027-05-01 或议定入职。预计 2027-01-05 面试。"
                       "推荐信 2026-12-21 截止（上海 12-22 05:59）。")
        self.assertEqual(pairs(job), [("申请", "2026-12-18"), ("推荐信", "2026-12-21")])
        self.assertFalse(job["review_date"])
        self.assertEqual(evaluate("开学时间为 2027-09-01")["deadline_nodes"], [])

    def test_manual_override_clear_and_resume(self):
        text, note = "2026-12-08", "2026-12-09 推荐信截止"
        manual = validate_milestones([
            {"kind": "导师", "date": " 2027-1-8 ", "note": " 选题 "},
            {"kind": "奖学金", "date": " 2-1 "},
            {"kind": "其他", "note": "尚未发布"},
        ])
        original = [dict(n) for n in manual]
        job = evaluate(text, note, manual=manual)
        self.assertEqual(pairs(job), [("导师", "2027-01-08"), ("奖学金", "02-01"), ("其他", "")])
        self.assertEqual((job["due"], job["review_md"]), ("2027-01-08", "02-01"))
        self.assertEqual(job["deadline_text"], text)
        self.assertEqual(job["source_note"], note)
        self.assertEqual(manual, original)
        self.assertEqual(pairs(evaluate(text, note, manual=validate_milestones([]))), [])
        self.assertEqual(pairs(evaluate(text, note, manual=validate_milestones(None))),
                         [("申请", "2026-12-08"), ("推荐信", "2026-12-09")])

    def test_dates_wrap_year_and_validate_leap_days(self):
        self.assertEqual(evaluate("1/1", today=date(2026, 12, 31))["review_days"], 1)
        self.assertEqual(evaluate("02-29", today=date(2028, 2, 29))["review_days"], 0)
        self.assertEqual(evaluate("02-29", today=date(2027, 2, 28))["review_days"], 366)
        self.assertFalse(pairs(evaluate("2027-02-29")))
        self.assertIsNone(evaluate("2027/28 学年")["review_days"])
        self.assertEqual(validate_milestones([{"date": "2-29", "kind": "其他"}])[0]["date"], "02-29")
        for value in [True, "01-01", [{}], [{"kind": "校级", "date": "01-01"}],
                      [{"kind": "申请", "date": "2027-02-29"}], [{"kind": "其他", "date": "04-31"}],
                      [{"kind": "申请", "date": "", "note": "  "}], [{"kind": "导师", "note": "x" * 1001}],
                      [{"kind": "导师", "note": "待定"}] * 51]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate_milestones(value)
