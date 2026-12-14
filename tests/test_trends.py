"""Exercise the profile on an in-memory database with synthetic import history."""
import json
import sqlite3
import unittest
from unittest.mock import patch

from app import database
from app.services import actions, excel_import, pool_import, preference, ranking, trends
from tests.test_import import xlsx
from tests.test_pool_import import BATCH, TODAY, candidate


class TrendsTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        for migration in database.MIGRATIONS:
            self.db.executescript(migration)
        actions.seed(self.db)
        self.header = ["学校", "岗位名称", "岗位编号", "备注"]

    def load(self, count=12, start=1, note="hidden-note", day=1):
        stamp = f"2026-12-{day:02}T10:00:00.000+08:00"
        source = xlsx(self.header, *[["hidden-school", f"HCI 用户实验 #{i}", f"JOB{i}", note]
                                    for i in range(start, start + count)])
        with patch.object(excel_import, "now", return_value=stamp):
            return excel_import.run(self.db, source, "hidden-filename.xlsx", commit=True)

    def act(self, kind, ids, rid=1, **fields):
        actions.act(self.db, dict(kind=kind, ids=list(ids), round_id=rid, **fields))

    def output(self):
        jobs = ranking.jobs_for(self.db, database.DEFAULTS)
        rows = [dict(dimension=d, name=n) for d, n in self.db.execute("SELECT dimension,name FROM tags")]
        history, rounds, *_ = preference._history(self.db)
        return trends.analyze(self.db, jobs, history, rounds, rows)

    def tag(self, name="HCI"):
        return next(t for t in self.output()["trends"]["tags"] if t["name"] == name)

    def run_record(self, batch, statuses=(), selected=(), outcome="imported"):
        stamp = "2026-12-14T12:34:56+08:00"
        self.db.execute("""INSERT INTO pool_runs
            (id,batch,created_at,updated_at,status,message,target,focus,context,items,imported_indices)
            VALUES (?,?,?,?,?,'hidden-message',1,'hidden-focus','{}',?,?)""",
                        (batch, batch, stamp, stamp, outcome, database.dump([
                            dict(index=i, status=status, school="hidden-school", url="https://hidden.example/")
                            for i, status in enumerate(statuses)]), database.dump(list(selected))))

    def test_empty_and_no_screening_signals(self):
        self.assertEqual(self.output(), dict(trends=dict(min_samples=5, rounds=[], tags=[]),
                                             batches=dict(items=[], sources=[])))
        self.load()
        self.act("expose", [1])
        self.act("skip", [1])
        self.act("edit", [2], fields={"application": "已申请"})
        self.db.execute("UPDATE jobs SET state='shortlist',favorite=1 WHERE id>2")
        self.act("compare", [3, 4], 2, result="left")
        data = self.output()
        self.assertEqual(data["trends"]["rounds"], [])
        self.assertEqual(data["trends"]["tags"], [])
        batch, = data["batches"]["items"]
        self.assertEqual((batch["tracked"], batch["evaluated"], batch["favorites"]), (12, 0, 0))
        self.assertIsNone(batch["rate"])
        self.assertIsNone(batch["favorite_rate"])

    def test_only_effective_screening_decisions_and_relevant_reasons_count(self):
        self.load()
        self.act("keep", [1, 2, 3])
        self.act("favorite", [1])
        self.act("reject", [4, 5, 6], reasons=["资助条件不满足"])
        self.act("reject", [7, 8], reasons=["研究方法不符合偏好"])
        self.act("compare", [1, 2], 2, result="neither", reasons=["研究方向不感兴趣"])
        hci, method = self.tag(), self.tag("User Experiments")
        a, = hci["points"]
        b, = method["points"]
        self.assertEqual((a["samples"], a["kept"], a["favorites"]), (3, 3, 1))
        self.assertEqual((a["rate"], a["low"], a["high"]), (None, None, None))
        self.assertEqual((b["samples"], b["kept"], b["rate"]), (5, 3, .6))
        self.assertEqual(method["direction"], "insufficient")
        self.assertIsNone(method["delta"])
        batch, = self.output()["batches"]["items"]
        self.assertEqual((batch["evaluated"], batch["kept"], batch["favorites"]), (8, 3, 1))
        self.assertEqual(batch["rate"], 3 / 8)
        self.act("undo", [])
        self.act("undo", [])
        self.assertIsNone(self.tag("User Experiments")["points"][0]["rate"])

    def test_last_two_eligible_rounds_wilson_bounds_and_insufficient_final_round(self):
        self.load(19)
        self.act("reject", range(1, 7), 1)
        self.act("keep", range(7, 13), 2)
        self.act("reject", range(13, 19), 3)
        self.act("keep", [19], 4)
        tag = self.tag()
        self.assertEqual((tag["direction"], tag["delta"], tag["from_round"], tag["to_round"]),
                         ("down", -1, 2, 3))
        zero, full, _, last = tag["points"]
        self.assertEqual((zero["low"], full["high"]), (0.0, 1.0))
        self.assertAlmostEqual(zero["high"], .39033, places=4)
        self.assertLess(zero["high"], full["low"])
        self.assertIsNone(last["rate"])
        self.act("undo", [])
        self.act("undo", [])
        self.assertEqual((self.tag()["direction"], self.tag()["delta"]), ("up", 1))

    def test_overlapping_intervals_do_not_trigger_a_direction(self):
        self.load(10)
        self.act("keep", [1, 2], 1)
        self.act("reject", [3, 4, 5], 1)
        self.act("keep", [6, 7, 8], 2)
        self.act("reject", [9, 10], 2)
        tag = self.tag()
        self.assertEqual(tag["direction"], "uncertain")
        self.assertAlmostEqual(tag["delta"], .2)
        self.assertEqual([r["evaluated"] for r in self.output()["trends"]["rounds"]], [5, 5])

    def test_excel_updates_and_duplicates_keep_feedback_with_the_original_insert(self):
        self.load(4)
        self.act("favorite", [1])
        self.act("reject", [2])
        self.load(4, day=2)
        updated = self.load(3, start=3, day=3, note="hidden-new")
        self.assertEqual((updated["new"], updated["updated"]), (1, 2))
        self.act("keep", [3, 4, 5])
        data = self.output()["batches"]
        third, second, first = data["items"]
        self.assertEqual((first["tracked"], first["evaluated"], first["kept"]), (4, 4, 3))
        self.assertFalse(first["sufficient"])
        self.assertEqual((second["duplicate"], second["tracked"], second["evaluated"]), (4, 0, 0))
        self.assertIsNone(second["rate"])
        self.assertEqual((third["tracked"], third["updated"], third["evaluated"]), (1, 2, 1))
        source, = data["sources"]
        self.assertEqual((source["source"], source["runs"], source["returned"]), ("Excel", 3, 11))
        self.assertTrue(source["sufficient"])
        self.assertEqual((source["new"], source["rate"], source["favorite_rate"]), (5, .8, .2))

    def test_codex_uses_completed_searches_actual_returns_and_attributed_additions(self):
        self.load(1)
        results = [candidate(), candidate(url="https://example.test/job/2", external_id="DEMO-2",
                                           title="Another topic")]
        pool_import.commit(self.db, results, BATCH, TODAY, [0])
        self.act("favorite", [2])
        self.run_record(BATCH, ["new", "new", "duplicate", "expired", "review"], [0])
        self.run_record("hidden-empty", outcome="empty")
        self.run_record("hidden-no-add", ["duplicate", "review"])
        for status in ("preview", "failed", "running", "cancelled"):
            self.run_record("hidden-" + status, ["new"], outcome=status)
        before = list(self.db.iterdump())
        output = self.output()
        self.assertEqual(before, list(self.db.iterdump()))
        self.assertNotIn("hidden", json.dumps(output))
        self.assertNotIn("https://", json.dumps(output))
        data = output["batches"]
        self.assertEqual(len(data["items"]), 4)
        codex = next(s for s in data["sources"] if s["source"] == "Codex")
        self.assertEqual((codex["runs"], codex["returned"], codex["duplicate"]), (3, 7, 2))
        self.assertEqual((codex["new"], codex["review"], codex["expired"]), (1, 3, 1))
        self.assertEqual((codex["tracked"], codex["evaluated"], codex["favorites"]), (1, 1, 1))
        self.assertEqual((codex["rate"], codex["favorite_rate"]), (1, 1))
        self.assertFalse(codex["sufficient"])
        self.assertEqual(sum(r["new"] for r in data["sources"]), 2)

    def test_profile_integrates_the_same_diagnostics_and_respects_tag_corrections(self):
        self.load(6)
        self.act("keep", [1, 2, 3, 4, 5])
        self.act("reject", [6], reasons=["自定义私人信息"])
        self.act("tags", [1], mode="replace", tag_ids=[])
        jobs = ranking.jobs_for(self.db, database.DEFAULTS)
        result = preference.analyze(self.db, database.DEFAULTS, jobs, diagnostics=True)
        section = {key: result[key] for key in ("trends", "batches")}
        self.assertEqual(section, self.output())
        self.assertNotIn("自定义私人信息", database.dump(section))
        self.assertNotIn("hidden-", database.dump(section))
        point, = self.tag()["points"]
        self.assertEqual(point["samples"], 4)
        self.assertIsNone(point["rate"])
        self.assertEqual(result["batches"]["items"][0]["evaluated"], 6)
        compact = preference.analyze(self.db, database.DEFAULTS, jobs, diagnostics=False)
        self.assertNotIn("trends", compact)
        self.assertNotIn("batches", compact)
