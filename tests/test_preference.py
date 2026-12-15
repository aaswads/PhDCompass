"""Exercise preference rules against real actions and a fresh in-memory database."""

import csv
import io
import json
import sqlite3
import unittest

from openpyxl import load_workbook

from app import database
from app.services import actions, ranking
from app.services.export import generate
from app.services.preference import analyze


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        for sql in database.MIGRATIONS:
            self.db.executescript(sql)
        actions.seed(self.db)
        self.config = json.loads(database.dump(database.DEFAULTS))
        for n in range(1, 5):
            data = dict(title=f"HCI {n}", school="Test University", qs="第81名（并列）",
                        country="测试地区", description="User Experiments", score=9,
                        funding="Fully funded", source="测试检索器", raw={"原始备注": "示例记录"})
            self.db.execute("INSERT INTO jobs(id,data,created_at,updated_at) VALUES(?,?,?,?)",
                            (n, database.dump(data), database.now(), database.now()))
            actions.auto_tag(self.db, n, data)

    def act(self, kind, ids=(), **more):
        actions.act(self.db, {"kind": kind, "ids": list(ids), **more})

    def extra(self, job_id, title="HCI"):
        data = {"title": title, "school": "Other", "score": 5}
        self.db.execute("INSERT INTO jobs(id,data,created_at,updated_at) VALUES(?,?,?,?)",
                        (job_id, database.dump(data), database.now(), database.now()))
        actions.auto_tag(self.db, job_id, data)

    def jobs(self):
        return ranking.jobs_for(self.db, self.config)

    def profile(self):
        return analyze(self.db, self.config, self.jobs())

    def row(self, name="HCI"):
        return next(r for r in self.profile()["rows"] if r["name"] == name)

    def test_placeholder_funding_and_rank_are_not_categories(self):
        jobs = self.jobs()
        jobs[0].update(qs="机构不适用，授位院校待确认", funding="国际全奖待审核")
        jobs[1].update(qs="待核", funding="待确认")
        p = analyze(self.db, self.config, jobs)
        rows = {r["name"]: r["total"] for r in p["rows"] if r["dimension"] in ("资助类型", "排名")}
        self.assertEqual(rows, {"QS 51–100": 2, "全奖": 2})
        self.assertEqual(p["total"], 4)

    def test_import_status_exposure_skip_and_application_are_not_votes(self):
        self.db.execute("UPDATE jobs SET state='archived' WHERE id=4")
        self.act("expose", [1])
        self.act("expose", [1])
        self.act("skip", [1])
        self.act("edit", [2], fields={"application": "已申请"})
        p = self.profile()
        self.assertEqual((p["exposed"], p["evaluated"], p["samples"]), (1, 0, 0))
        self.assertEqual(p["confidence"], "数据不足")
        self.assertFalse(p["learned_interests"] or p["bias"] or p["suggest_decrease"])
        self.assertIsNone(self.row()["score"])
        self.assertIsNone(self.row()["favorite_rate"])
        self.assertEqual(self.row("Robotics")["exposed"], 0)

    def test_favorite_replaces_keep_undo_removes_decision(self):
        self.act("keep", [1, 2, 3])
        self.act("favorite", [1])
        self.assertEqual(self.row()["score"], round((3 + 1 + 1) / 3, 3))
        self.assertEqual(self.row()["favorite_rate"], 1 / 3)
        self.act("unfavorite", [1])
        self.assertEqual(self.row()["score"], 1)
        self.act("undo")
        self.assertEqual(self.profile()["favorites"], 1)
        self.act("undo")
        self.assertEqual(self.profile()["favorites"], 0)
        self.act("undo")
        self.assertEqual(self.row()["samples"], 0)
        self.assertEqual(self.profile()["learned_interests"], [])

    def test_practical_reasons_do_not_lower_research_scores(self):
        self.act("reject", [1, 2, 3], reasons=["资助条件不满足", "已截止", "学校排名不符合要求"])
        self.act("reject", [4], reasons=["研究方法不符合偏好", "自定义理由"])
        topic = self.row()
        self.assertEqual(topic["evaluated"], 4)
        self.assertEqual(topic["samples"], 0)
        self.assertEqual(topic["reasons"]["已截止"], 3)
        self.assertEqual(self.row("User Experiments")["samples"], 1)
        self.assertEqual(self.row("QS 51–100")["score"], -2)
        self.assertEqual(self.row("全奖")["score"], -2)
        self.assertIsNone(self.row("测试地区")["score"])
        self.assertEqual(self.profile()["bias"], [])
        self.act("restore", [1, 2, 3])
        self.assertNotIn("已截止", self.profile()["reasons"])
        self.assertEqual(self.row("全奖")["samples"], 0)

    def test_research_rejection_bias_and_user_override(self):
        self.act("reject", [1, 2], reasons=["研究方向不感兴趣"])
        self.assertEqual(self.profile()["bias"], [])
        self.assertIsNone(self.row()["score"])
        self.act("reject", [3], reasons=["研究方向不感兴趣", "申请条件不满足"])
        self.assertEqual(self.row()["score"], -2)
        self.assertIn("3/3", self.profile()["bias"][0])
        self.assertNotIn("HCI", self.profile()["suggest_decrease"])
        self.extra(5)
        self.act("reject", [4, 5])
        self.assertIn("HCI", self.profile()["suggest_decrease"])
        self.config["explicit"].update(interests="hci，Education", hard="必须有全额资助")
        self.assertNotIn("HCI", self.profile()["suggest_decrease"])
        self.assertIn("Education", self.profile()["suggest_increase"])
        self.assertEqual(self.profile()["explicit"]["hard"], "必须有全额资助")

    def test_low_match_bias_custom_weights_and_manual_tag_correction(self):
        for job in self.jobs():
            job["score"] = 5
            self.db.execute("UPDATE jobs SET data=? WHERE id=?", (database.dump(job), job["id"]))
        self.config["weights"]["favorite"] = 4
        self.act("favorite", [1, 2, 3])
        self.assertEqual(self.row()["score"], 4)
        self.assertNotIn("HCI", self.profile()["learned_interests"])
        self.extra(5)
        self.act("favorite", [4, 5])
        self.assertIn("HCI", self.profile()["learned_interests"])
        self.assertTrue(any("低分" in f for f in self.profile()["bias"]))
        self.config["explicit"]["avoid"] = "HCI"
        self.assertNotIn("HCI", self.profile()["learned_interests"])
        self.act("tags", [1, 4, 5], mode="replace", tag_ids=[])
        self.assertEqual(self.row()["samples"], 2)
        self.assertIsNone(self.row()["score"])

    def test_same_topic_wins_and_comparison_only_rounds(self):
        self.act("keep", [1, 2, 3])
        self.act("compare", [1, 2], result="left", round_id=2)
        self.act("compare", [1, 3], result="left", round_id=2)
        self.assertEqual(self.row()["wins"], 1)
        self.assertEqual(self.row()["score"], 1)
        self.assertEqual(self.row()["comparison"]["cross_decisive"], 0)
        self.assertEqual(self.profile()["comparison"]["decisive"], 2)
        self.assertEqual(self.profile()["rounds"][1]["evaluated"], 0)
        self.assertIsNone(self.profile()["rounds"][1]["shortlist_rate"])
        self.assertEqual([r["round_id"] for r in self.profile()["rounds"]], [1, 2])
        self.act("undo")
        self.act("undo")
        self.assertEqual(self.row()["score"], 1)
        self.act("compare", [1, 2], result="neither", reasons=["已截止"])
        self.assertEqual(self.row()["samples"], 3)
        self.assertEqual(self.row()["score"], 1)

    def test_comparison_and_application_history_do_not_replace_screening(self):
        self.act("favorite", [1, 2])
        self.act("keep", [3])
        self.db.execute("UPDATE jobs SET state='shortlist', application='已申请' WHERE id=4")
        self.act("compare", [1, 4], result="neither", round_id=3)
        self.act("compare", [2, 3], result="pass", round_id=3)
        p = self.profile()
        self.assertEqual((p["evaluated"], p["shortlisted"], p["favorites"]), (3, 3, 2))
        self.assertEqual(p["applications"]["submitted"], 1)
        self.assertEqual(p["applications"]["active_submitted"], 0)
        self.assertEqual(p["comparison"]["unexplained_neither"], 1)
        self.assertEqual(p["comparison"]["passes"], 1)
        self.assertEqual(self.row()["score"], round(7 / 3, 3))
        self.act("compare", [2, 3], result="neither", reasons=["研究方法不符合偏好"])
        self.assertEqual(self.row()["score"], round(7 / 3, 3))
        self.assertEqual(self.row("User Experiments")["negative_samples"], 2)
        self.assertEqual(self.profile()["comparison"]["reasons"], {"研究方法不符合偏好": 1})
        self.act("undo")
        self.assertEqual(self.row("User Experiments")["negative_samples"], 0)

    def test_distinct_winners_and_cross_tag_pair_threshold(self):
        self.extra(5)
        self.extra(6, "Robotics")
        self.act("keep", [1, 2, 3, 4, 5, 6])
        for i in [1, 2, 3, 4, 4]:
            self.act("compare", [i, 6], result="left")
        self.assertEqual(self.row()["comparison_bonus"], 0)
        self.act("compare", [6, 5], result="right")
        self.assertEqual(self.row()["comparison"]["cross_decisive"], 5)
        self.assertEqual(self.row()["comparison_bonus"], round(10 / 9, 3))
        self.assertEqual(self.row()["score"], round(1 + 10 / 9, 3))
        self.act("undo")
        self.assertEqual(self.row()["score"], 1)

    def test_unexplained_rejects_alone_cannot_demote_a_keyword(self):
        self.extra(5)
        self.act("reject", [1, 2, 3, 4, 5])
        self.assertEqual(self.row()["score"], -2)
        self.assertNotIn("HCI", self.profile()["suggest_decrease"])

    def test_combined_terms_share_examples_and_respect_corrections(self):
        self.act("keep", [1, 2, 3, 4])
        self.assertEqual(self.profile()["combinations"], [])
        self.extra(5, "HCI User Experiments")
        self.act("favorite", [5])
        expected = dict(terms=["HCI", "User Experiments"], samples=5, positive=5, favorites=1)
        self.assertEqual(self.profile()["combinations"], [expected])
        self.extra(6, "HCI User Experiments")
        self.act("reject", [6], reasons=["资助条件不满足"])
        self.assertEqual(self.profile()["combinations"], [expected])
        self.extra(7, "HCI User Experiments")
        self.act("reject", [7], reasons=["研究方法不符合偏好"])
        self.assertEqual(self.profile()["combinations"], [{**expected, "samples": 6}])
        self.act("undo")
        self.assertEqual(self.profile()["combinations"], [expected])
        self.assertIn("HCI × User Experiments", generate(self.db, self.config, self.jobs(), "report").decode())
        self.config["explicit"]["avoid"] = "hci"
        self.assertEqual(self.profile()["combinations"], [])

    def test_exports_round_trip_and_untrusted_text(self):
        unsafe = "  =1+1,\n<script>"
        self.act("edit", [1], fields={"note": unsafe, "plan": "@SUM(B3)"})
        self.act("favorite", [1])
        self.config["explicit"].update(hard="<script>", interests="![test](host)")
        jobs = self.jobs()
        jobs[0]["raw"]["long"] = "a" * 40000

        def output(fmt):
            return generate(self.db, self.config, jobs, fmt)

        parsed = json.loads(output("json"))
        self.assertEqual(parsed["jobs"], jobs)
        self.assertEqual(parsed["events"][-1]["after"]["note"], unsafe)
        self.assertTrue(parsed["job_tags"])
        profile = json.loads(output("profile"))
        self.assertEqual(profile["samples"], 1)
        self.assertEqual(profile["version"], 3)
        self.assertIn("validation", profile)
        self.assertIn("batches", profile)
        self.assertIn("trends", profile)
        self.assertNotIn("ranking", profile)
        self.assertNotIn("_tag_aliases", profile)
        report = output("report").decode()
        self.assertIn("留空", report)
        self.assertIn("不写占位", report)
        self.assertNotIn("标注待核实", report)
        self.assertIn("个人排序回测", report)
        self.assertIn("标签偏好变化", report)
        self.assertIn("检索批次反馈", report)
        self.assertNotIn("个人排序 0.0%", report)
        self.assertIn("数据不足", report)
        self.assertNotIn("<script>", report)
        self.assertNotIn("![test]", report)
        rows = list(csv.DictReader(io.StringIO(output("csv").decode("utf-8-sig"))))
        self.assertEqual(len(rows), len(jobs))
        self.assertEqual(rows[0]["个人备注"], "'" + unsafe)
        self.assertTrue(rows[0]["申请计划"].startswith("'"))
        wb = load_workbook(io.BytesIO(output("xlsx")))
        self.addCleanup(wb.close)
        self.assertEqual(wb["岗位"].max_row, 5)
        self.assertEqual(wb["行为日志"].max_row, 3)
        self.assertFalse(any(c.data_type == "f" for sheet in wb for row in sheet for c in row))
        self.assertIn(unsafe, [c.value for c in wb["岗位"][2]])
        raw = "".join(r[-1] for r in wb["长文本"].iter_rows(values_only=True, min_row=2))
        self.assertEqual(json.loads(raw), jobs[0]["raw"])
        with self.assertRaises(ValueError):
            output("xls")
