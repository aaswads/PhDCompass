"""Isolated action and persistence checks; never opens the user's database."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import database
from app.services import comparisons
from app.services.actions import CATALOG, act, auto_tag, manage_tag


class ActionsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = patch.object(database, "DB_PATH", Path(directory.name) / "isolated.sqlite")
        path.start()
        self.addCleanup(path.stop)
        database.init_db()
        self.data = {"title": "HCI in Education 用户实验", "qs": "=42", "funding": "竞争全奖"}
        with database.session(write=True) as db:
            db.execute("INSERT INTO batches VALUES(1,'test.xlsx',?,'{}')", (database.now(),))
            for job_id in range(1, 5):
                db.execute("""INSERT INTO jobs(id,data,batch_id,created_at,updated_at)
                              VALUES(?,?,1,?,?)""", (job_id, database.dump(self.data),
                                                    database.now(), database.now()))
                auto_tag(db, job_id, self.data)

    def action(self, kind, ids=(1,), **kwargs):
        with database.session(write=True) as db:
            return act(db, {"kind": kind, "ids": list(ids), **kwargs})

    def tag(self, kind, **kwargs):
        with database.session(write=True) as db:
            return manage_tag(db, {"kind": kind, **kwargs})

    def rows(self, sql, *values):
        with database.session() as db:
            return [dict(row) for row in db.execute(sql, values)]

    def job(self, job_id=1):
        return self.rows("SELECT * FROM jobs WHERE id=?", job_id)[0]

    def origins(self, job_id=1):
        return {row["name"]: row["origin"] for row in self.rows(
            "SELECT t.name,jt.origin FROM job_tags jt JOIN tags t ON jt.tag_id=t.id WHERE job_id=?",
            job_id)}

    def test_exposures_skips_and_undo_survive_restart(self):
        self.action("expose", round_id=4)
        self.action("skip", round_id=4)
        self.assertEqual(self.job()["state"], "pending")
        skipped = self.job()["skipped"]
        self.assertGreater(skipped, 0)
        self.action("skip", ids=[2])
        self.assertGreater(self.job(2)["skipped"], skipped)
        self.action("keep", ids=[2])
        database.init_db()
        self.assertEqual(self.job(2)["state"], "shortlist")
        self.assertEqual(self.action("undo")["ids"], [2])
        self.assertEqual(self.job(2)["state"], "pending")
        self.assertGreater(self.job(2)["skipped"], skipped)
        self.action("undo")
        self.action("undo")
        self.assertEqual(self.job()["skipped"], 0)
        self.assertEqual(len(self.rows("SELECT * FROM events WHERE undone=1")), 3)
        exposure = self.rows("SELECT * FROM events WHERE kind='expose'")[0]
        self.assertEqual((exposure["round_id"], exposure["batch_id"]), (4, 1))
        self.assertTrue(exposure["created_at"])
        self.assertIn("HCI", [tag["name"] for tag in json.loads(exposure["tags"])])
        with self.assertRaises(ValueError):
            self.action("undo")

    def test_favorite_application_and_personal_edits_are_independent(self):
        self.action("favorite")
        self.assertEqual((self.job()["favorite"], self.job()["state"]), (1, "shortlist"))
        self.action("edit", fields={"application": "已申请", "plan": "周末", "interest": 0,
                                    "eligible": False, "note": "example"})
        self.action("unfavorite")
        self.assertEqual(self.job()["state"], "shortlist")
        self.assertEqual(self.job()["favorite"], 0)
        self.action("undo")
        self.assertEqual(self.job()["favorite"], 1)
        self.action("undo")
        job = self.job()
        self.assertEqual((job["state"], job["favorite"], job["touched"]), ("pending", 0, 1))
        self.assertEqual((job["application"], job["interest"], job["eligible"]), ("已申请", 0, 0))
        self.assertEqual((job["plan"], job["note"]), ("周末", "example"))
        self.assertEqual(len(self.rows("SELECT * FROM events WHERE kind='application'")), 1)
        self.action("edit", fields={"interest": None, "eligible": None})
        self.assertIsNone(self.job()["interest"])
        self.assertIsNone(self.job()["eligible"])

    def test_archiving_and_restoration_are_grouped(self):
        self.action("favorite")
        self.action("keep", [2])
        reasons = ["申请条件不满足", "我的原因"]
        self.action("reject", [1, 2], reasons=[*reasons, reasons[0]])
        self.assertEqual((self.job()["state"], self.job()["favorite"]), ("archived", 0))
        self.assertEqual(json.loads(self.job(2)["reasons"]), reasons)
        self.action("restore", [2], target="shortlist")
        self.assertEqual(self.job(2)["state"], "shortlist")
        self.action("restore")
        self.assertEqual(self.job()["state"], "pending")
        self.action("undo")
        self.action("undo")
        self.assertEqual(json.loads(self.job()["reasons"]), reasons)
        self.assertEqual(self.action("undo")["ids"], [1, 2])
        self.assertEqual([self.job(i)["favorite"] for i in [1, 2]], [1, 0])
        self.assertEqual([self.job(i)["state"] for i in [1, 2]], ["shortlist", "shortlist"])

    def test_reorder_filtered_subset_and_invalid_batch(self):
        self.action("keep", [1, 2, 3, 4])
        with self.assertRaises(ValueError):
            self.action("undo", expected_kind="compare")
        self.action("reorder", [4, 2])
        rows = self.rows("SELECT id FROM jobs ORDER BY position,id")
        self.assertEqual([r["id"] for r in rows], [1, 4, 3, 2])
        with self.assertRaises(ValueError):
            self.action("reject", [1, 999])
        with self.assertRaises(ValueError):
            self.action("edit", [1, 2], fields={"interest": 10.1})
        with self.assertRaises(ValueError):
            self.action("edit", fields={"favorite": 1})
        with self.assertRaises(ValueError):
            self.action("tags", [1, 2], tag_ids=[1, 9999])
        self.assertEqual(self.job()["state"], "shortlist")
        self.assertIsNone(self.job()["interest"])
        self.assertEqual(self.origins()["HCI"], "auto")

    def test_automatic_and_manual_labels_across_reimport(self):
        self.assertCountEqual(
            [(row["dimension"], row["name"]) for row in self.rows("SELECT dimension, name FROM tags")],
            [(dimension, name) for dimension, labels in CATALOG.items() for name in labels],
        )
        self.assertNotIn("Fully Funded", self.origins())
        self.assertIn("QS Top 150", self.origins())
        new_id = self.tag("create", name="Custom", dimension="个人标签")["id"]
        self.action("favorite")
        self.action("tags", [1, 2], tag_ids=[new_id])
        self.action("tags", [1], tag_ids=[new_id], mode="replace")
        self.action("undo")
        database.init_db()
        with database.session(write=True) as db:
            for job_id in [1, 2]:
                auto_tag(db, job_id, {**self.data, "tags": "HCI, Custom；外部原文"})
        self.assertEqual(self.origins()["HCI"], "blocked")
        self.assertEqual(self.origins(2)["HCI"], "auto")
        self.assertEqual(self.origins()["外部原文"], "auto")
        self.assertEqual(self.origins()["Custom"], "manual")
        self.assertEqual(self.origins(2)["Custom"], "manual")
        self.assertEqual(self.job()["state"], "pending")

    def test_merge_delete_and_rename_leave_historical_snapshots_intact(self):
        hci = self.rows("SELECT id FROM tags WHERE name='HCI'")[0]["id"]
        other = self.rows("SELECT id FROM tags WHERE name='Education'")[0]["id"]
        self.action("expose")
        self.action("tags", tag_ids=[hci])
        with self.assertRaises(ValueError):
            self.tag("merge", id=hci, target_id=other)
        with self.assertRaises(ValueError):
            self.tag("delete", id=other)
        self.tag("merge", id=hci, target_id=other, confirm=True)
        self.assertEqual(self.origins()["Education"], "manual")
        self.tag("update", id=other, name="教育交互", dimension="应用场景")
        with database.session(write=True) as db:
            auto_tag(db, 2, {"title": "HCI"})
        self.assertEqual(self.origins(2)["教育交互"], "auto")
        self.tag("delete", id=other, confirm=True)
        database.init_db()
        with database.session(write=True) as db:
            auto_tag(db, 1, {**self.data, "tags": ["HCI", "Education"]})
        self.assertFalse({"HCI", "Education", "教育交互"}.intersection(self.origins()))
        snap = json.loads(self.rows("SELECT tags FROM events WHERE kind='expose'")[0]["tags"])
        self.assertTrue({"HCI", "Education"}.issubset(tag["name"] for tag in snap))

    def test_uncertain_funding_or_rank_never_becomes_a_confirmed_label(self):
        with database.session(write=True) as db:
            for job_id, text in enumerate(["竞争全奖", "需另获全奖", "国际全奖待确认"], 1):
                auto_tag(db, job_id, {"funding": text, "qs": "71／=185"})
            auto_tag(db, 4, {"funding": "Fully Funded", "qs": "150"})
        for job_id in (1, 2, 3):
            self.assertNotIn("Fully Funded", self.origins(job_id))
            self.assertNotIn("QS Top 150", self.origins(job_id))
        self.assertEqual(self.origins(4), {"Fully Funded": "auto", "QS Top 150": "auto"})

    def test_tag_merge_keeps_manual_exclusions_above_automatic_assignments(self):
        hci = self.rows("SELECT id FROM tags WHERE name='HCI'")[0]["id"]
        other = self.rows("SELECT id FROM tags WHERE name='Education'")[0]["id"]
        with database.session(write=True) as db:
            auto_tag(db, 1, {"title": "HCI"})
        self.action("tags", tag_ids=[], mode="replace")
        with database.session(write=True) as db:
            # Job 1 rejects HCI. A later import adds Education independently.
            auto_tag(db, 1, self.data)
        self.assertEqual(self.origins()["Education"], "auto")
        self.tag("merge", id=hci, target_id=other, confirm=True)
        self.assertEqual(self.origins()["Education"], "blocked")
        with database.session(write=True) as db:
            auto_tag(db, 1, self.data)
        self.assertEqual(self.origins()["Education"], "blocked")

    def test_pairwise_elo_pass_tie_neither_and_undo(self):
        self.action("favorite", [1, 2])
        for result, expected in [("left", (1516, 1484)), ("right", (1484, 1516)),
                                 ("tie", (1500, 1500)), ("pass", (1500, 1500)),
                                 ("neither", (1500, 1500))]:
            with self.subTest(result=result):
                reply = self.action("compare", [1, 2], result=result)
                self.assertEqual(tuple(self.job(i)["elo"] for i in (1, 2)), expected)
                self.assertEqual(self.job()["comparisons"], int(result not in ("neither", "pass")))
                self.assertEqual(self.job()["state"], "archived" if result == "neither" else "shortlist")
                pair = self.rows("SELECT * FROM events WHERE group_id=? ORDER BY id", reply["group_id"])
                self.assertEqual([r["other_id"] for r in pair], [2, 1])
                if result == "left":
                    self.assertEqual([json.loads(r["after"])["result"] for r in pair], ["win", "lose"])
                self.assertEqual(self.action("undo")["ids"], [1, 2])
                for i in [1, 2]:
                    job = self.job(i)
                    self.assertEqual((job["favorite"], job["elo"], job["comparisons"]), (1, 1500, 0))
        with self.assertRaises(ValueError):
            self.action("compare", [1, 1], result="tie")
        with self.assertRaises(ValueError):
            self.action("compare", [1, 3], result="tie")

    def aggregate(self, *ids):
        jobs = [self.job(i) for i in ids]
        with database.session() as db:
            comparisons.annotate(db, jobs)
            return jobs, comparisons.rated_pairs(db)

    def test_estimates_use_both_sides_across_rounds_and_leave_interest_untouched(self):
        self.action("keep", [1, 2, 3])
        self.action("edit", fields={"interest": 4.5})
        self.action("compare", [1, 2], result="left")
        self.action("compare", [2, 1], result="tie", round_id=2)
        self.action("compare", [3, 1], result="left", round_id=2)
        self.action("compare", [1, 2], result="pass", round_id=2)
        self.action("compare", [1, 3], result="neither", reasons=["已截止"], round_id=2)

        # A single-job detail view must still count opponents outside the result set.
        (j,), pairs = self.aggregate(1)
        self.assertEqual(j["comparison"], dict(wins=1, losses=1, ties=1, passes=1, neither=1,
                                                rated=3, total=5, opponents=2))
        self.assertEqual(j["interest_estimate"], 50)
        self.assertEqual(j["interest"], 4.5)
        self.assertEqual(pairs, [[1, 2], [1, 3]])
        self.assertEqual(json.loads(j["reasons"]), ["已截止"])
        others, _ = self.aggregate(2, 3, 4)
        self.assertEqual([j["interest_estimate"] for j in others], [41.7, 60, None])
        self.assertTrue(all(j["interest"] is None for j in others))
        for _ in range(3):
            self.action("undo", expected_kind="compare")
        (j,), pairs = self.aggregate(1)
        self.assertEqual(j["interest_estimate"], 58.3)
        self.assertEqual(j["comparison"]["total"], 2)
        self.assertEqual(pairs, [[1, 2]])
        self.action("undo")
        self.action("undo")
        (j,), pairs = self.aggregate(1)
        self.assertIsNone(j["interest_estimate"])
        self.assertEqual(pairs, [])

    def test_only_pass_or_neither_is_unknown_even_in_a_large_result(self):
        self.action("keep", [1, 2])
        self.action("compare", [2, 1], result="pass")
        self.action("compare", [1, 2], result="neither")
        jobs = [{"id": number} for number in range(1, 260)]
        with database.session() as db:
            comparisons.annotate(db, [])
            comparisons.annotate(db, jobs)
            self.assertEqual(comparisons.rated_pairs(db), [])
        self.assertTrue(all(j["interest_estimate"] is None for j in jobs))
        self.assertEqual(jobs[0]["comparison"]["total"], 2)
        self.assertEqual(jobs[0]["comparison"]["rated"], 0)
        self.assertEqual(jobs[2]["comparison"]["total"], 0)
        self.assertEqual(json.loads(self.job()["reasons"]), [])

    def test_tracking_and_deadline_overrides_persist_through_undo(self):
        nodes = [{"date": "2027-01-08", "kind": "申请", "note": "缴费"},
                 {"date": "1-15", "kind": "推荐信", "note": "确认年份"}]
        self.action("keep", [1, 2])
        self.action("compare", [1, 2], result="right")
        self.action("edit", fields={"track": "paused", "milestones": nodes})
        self.action("undo")
        database.init_db()
        job = self.job()
        nodes[1]["date"] = "01-15"
        self.assertEqual(job["track"], "paused")
        self.assertEqual(json.loads(job["milestones"]), nodes)
        evt = self.rows("SELECT * FROM events WHERE kind='edit'")[0]
        self.assertEqual(json.loads(evt["before"])["track"], "auto")
        self.assertIsNone(json.loads(evt["before"])["milestones"])
        self.assertEqual(json.loads(evt["after"])["milestones"], nodes)
        undo = self.rows("SELECT * FROM events WHERE kind='undo' AND job_id=1")[0]
        self.assertEqual(json.loads(undo["after"])["milestones"], nodes)
        self.action("edit", fields={"track": "lead", "milestones": []})
        self.assertEqual(self.job()["milestones"], "[]")
        self.action("edit", fields={"track": "open", "milestones": None})
        self.assertIsNone(self.job()["milestones"])
        for fields in [{"track": "unrecognized"}, {"milestones": "text"},
                       {"track": "auto", "milestones": [{"date": "2027-02-30", "kind": "申请"}]}]:
            with self.assertRaises(ValueError):
                self.action("edit", fields=fields)
        self.assertEqual(self.job()["track"], "open")
