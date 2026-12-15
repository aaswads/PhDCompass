"""Offline identity examples and reversible decisions on a disposable local database."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database
from app.main import app
from app.services import duplicates, pool_import
from tests.test_pool_import import BATCH, TODAY, candidate


FIRST = candidate(school="示例大学", title="Alex A / Bo B｜城市绿地与校园规划（4321）",
                  advisor="Alex A / Bo B", external_id="",
                  url="https://www.school.example/projects/green-spaces-and-planning")
SECOND = candidate(school="Example University", title="Urban green spaces and campus planning",
                   advisor="Dr. Alex A、Bo B", external_id="",
                   url="https://cdn.school.example/projects/green-spaces-and-planning/?utm_source=local#intro")


class DuplicatesTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(folder) / "data" / "test.sqlite3"))
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1"))

    def seed(self, *items):
        with database.session(True) as db:
            db.executemany("""INSERT INTO jobs(data, created_at, updated_at, state, note)
                              VALUES (?,?,?,'shortlist',?)""",
                           [(database.dump(item), database.now(), database.now(), "备注 " + item["title"])
                            for item in items])

    def read(self):
        response = self.client.get("/api/duplicates")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def post(self, action, expected=200, **payload):
        result = self.client.post("/api/duplicates/" + action, json=payload, headers={"X-Compass": "local"})
        self.assertEqual(result.status_code, expected, result.text)
        return result.json()

    def decide(self, pair, primary, expected=200):
        return self.post("decide", expected, primary_id=primary,
                         **{k: pair[k] for k in ("left_id", "right_id", "signature")})

    def records(self):
        with database.session() as db:
            return [tuple(row) for table in ("jobs", "events", "job_tags")
                    for row in db.execute("SELECT * FROM " + table)]

    def test_alias_url_advisors_and_bilingual_titles_apply_to_search_and_existing_data(self):
        self.seed(FIRST)
        with database.session() as db:
            result = pool_import.preview(db, [SECOND], BATCH, TODAY)["items"][0]
            self.assertIn(result["status"], ("review", "duplicate"))
            self.assertFalse(result["recheck"])
            self.assertIn("#1", result["message"])
            self.assertNotEqual(pool_import._url_key(FIRST["url"]), pool_import._url_key(SECOND["url"]))
        self.seed(SECOND)
        pair, = self.read()["pairs"]
        self.assertIn("不同域名下详情路径相同", pair["reasons"])
        self.assertIn("导师一致", pair["reasons"])
        self.seed(candidate(title="植物生态研究（Plant ecology research）", external_id="",
                            url="https://research.example/1"),
                  candidate(title="Plant ecology research", external_id="",
                            url="https://another.example/2"))
        self.assertEqual(len(self.read()["pairs"]), 2)

    def test_shared_admission_page_and_distinct_codes_are_not_suggested_or_mergeable(self):
        shared = {"url": "https://admission.example/projects", "advisor": "Alex A", "external_id": ""}
        self.seed(candidate(**shared, title="Alex A｜校园种植（DEMO-GR-2）"),
                  candidate(**shared, title="Alex A｜城市公园（DEMO-GR-1）"),
                  candidate(**shared, title="Alex A｜完全不同的第三个课题"))
        self.assertFalse(self.read()["pairs"])
        self.post("decide", 400, left_id=1, right_id=2, primary_id=1, signature="")
        with database.session() as db:
            incoming = candidate(**{**shared, "external_id": "DEMO-GR-1"}, title="Other language")
            result = pool_import.preview(db, [incoming], BATCH, TODAY)["items"][0]
            self.assertEqual(result["status"], "duplicate")
            self.assertIn("#2", result["message"])

    def test_programme_page_alone_is_insufficient_even_with_same_supervisor(self):
        shared = {"url": "https://admission.example/funded-doctoral-projects",
                  "advisor": "Alex A", "external_id": ""}
        self.seed(candidate(**shared, title="Alex A｜林下植物的多样性"),
                  candidate(**shared, title="Alex A｜社区花园规划"))
        self.assertFalse(self.read()["pairs"])

    def test_reimported_copy_can_preserve_an_existing_archive_decision(self):
        self.seed(FIRST, SECOND)
        with database.session(True) as db:
            db.execute("UPDATE jobs SET state='archived' WHERE id=1")
            db.execute("UPDATE jobs SET state='pending' WHERE id=2")
        original = self.records()
        pair, = self.read()["pairs"]
        self.decide(pair, 1)
        self.assertEqual(self.records(), original)
        self.assertEqual(self.client.get("/api/jobs/2").json()["duplicate_of"], 1)

    def test_soft_merge_and_undo_leave_jobs_and_preference_history_untouched(self):
        self.seed(FIRST, SECOND)
        with database.session(True) as db:
            db.execute("INSERT INTO events(job_id,kind,created_at) VALUES (2,'keep',?)", (database.now(),))
            db.execute("UPDATE jobs SET interest=8.7, plan='读论文' WHERE id=2")
        original = self.records()
        pair, = self.read()["pairs"]
        decision = self.decide(pair, 1)
        self.assertEqual(original, self.records())
        self.assertFalse(self.read()["pairs"])
        self.assertEqual(self.read()["decisions"][0]["copy_id"], 2)
        self.assertEqual(self.client.get("/api/jobs/2").json()["duplicate_of"], 1)
        with database.session() as db:
            self.assertEqual(duplicates.attach(db, [{"id": 2}]), [{"id": 2, "duplicate_of": 1}])
        self.decide(pair, 2, 400)
        self.post("undo", **decision)
        self.post("undo", 400, **decision)
        self.assertIsNone(self.client.get("/api/jobs/2").json()["duplicate_of"])
        self.assertEqual(original, self.records())
        self.assertEqual(self.read()["pairs"], [pair])

    def test_validate_against_newest_job_state_and_protect_active_work(self):
        self.seed(FIRST, SECOND)
        pair, = self.read()["pairs"]
        self.decide(pair, 999, 400)
        self.decide(pair, True, 422)
        with database.session(True) as db:
            db.execute("UPDATE jobs SET note='刚刚更新' WHERE id=1")
        self.decide(pair, 1, 400)
        for sql, clue in [
            ("UPDATE jobs SET favorite=1 WHERE id=2", "心动"),
            ("UPDATE jobs SET application='准备申请' WHERE id=2", "准备申请"),
            ("INSERT INTO daily_actions(job_id,started) VALUES(2,1)", "当前任务"),
            ("UPDATE daily_actions SET started=0,pinned=1 WHERE job_id=2", "置顶"),
            ("UPDATE jobs SET application='已申请' WHERE id=2", "申请记录")
        ]:
            with self.subTest(sql=sql):
                with database.session(True) as db:
                    db.execute(sql)
                pair, = self.read()["pairs"]
                self.assertIn(clue, pair["blocked"]["1"])
                self.decide(pair, 1, 400)
        self.decide(pair, 2)
        with database.session(True) as db:
            db.execute("UPDATE jobs SET application='面试中' WHERE id=1")
            self.assertIsNone(duplicates.attach(db, [{"id": 1}])[0]["duplicate_of"])
        self.assertTrue(self.read()["decisions"][0]["protected"])

    def test_different_topics_cannot_be_indirectly_merged_through_a_third_job(self):
        self.seed(FIRST, SECOND, FIRST)
        first, second, third = self.read()["pairs"]
        self.decide(first, None)
        self.decide(second, second["left_id"])
        self.assertFalse(self.read()["pairs"])
        self.decide(third, third["left_id"], 400)
        self.assertEqual(len(self.read()["decisions"]), 2)
        self.post("undo", id=self.read()["decisions"][1]["id"])
        remaining, = self.read()["pairs"]
        self.decide(remaining, remaining["right_id"], 400)
        self.decide(remaining, remaining["left_id"])
