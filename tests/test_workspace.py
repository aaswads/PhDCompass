"""Exercise the mounted application, API transactions and recovery on a private database."""
import io
import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import database
from app.main import app
from app.services.ranking import annotate
from tests.test_import import xlsx


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.db_path = Path(folder) / "data" / "trial.sqlite3"
        self.enterContext(patch.object(database, "DB_PATH", self.db_path))
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1"))
        self.headers = {"X-Compass": "local"}
        self.example = xlsx(["学校", "岗位名称", "研究匹配/10", "申请截止日期"],
                            ["示例学校", "HCI Alpha", 9.325, "2099-01-10"],
                            ["示例学校", "Robotics Beta", None, "全年滚动"])

    def post(self, path, **payload):
        res = self.client.post('/api/'+path, json=payload, headers=self.headers)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def read(self):
        return self.client.get("/api/state").json()

    def load(self, commit=True):
        result = self.client.post("/api/import", files={"file": ("sample.xlsx", self.example)},
                                  data={"commit": str(commit)}, headers=self.headers)
        self.assertEqual(result.status_code, 200)
        return result.json()

    def test_guarded_local_writes_and_static_files(self):
        self.assertEqual(self.client.post("/api/backup").status_code, 403)
        self.assertEqual(self.client.get("/api/state", headers={"Host": "example.test"}).status_code, 400)
        self.assertEqual(self.client.get("/data/compass.sqlite3").status_code, 404)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertIn("default-src 'self'", self.client.get("/").headers["Content-Security-Policy"])
        self.assertEqual(self.client.get("/assets/sprite.svg").status_code, 200)
        self.assertEqual(self.client.get("/js/app.js").status_code, 200)

    def test_preview_repeat_restart_and_exchange(self):
        self.assertEqual(self.load(False)["new"], 2)
        self.assertFalse(self.read()["jobs"])
        self.load()
        self.post("actions", kind="expose", ids=[1])
        self.post("actions", kind="skip", ids=[1])
        self.post("actions", kind="expose", ids=[2])
        self.post("actions", kind="favorite", ids=[2])
        self.post("actions", kind="edit", ids=[2], fields={"interest": 9, "note": "保留"})
        self.assertEqual(self.load()["duplicate"], 2)
        database.init_db()
        state = self.read()
        self.assertEqual(state["progress"]["skipped"], [1])
        self.assertEqual(state["progress"]["current"], 2)
        self.assertEqual(state["jobs"][0]["score"], 9.325)
        self.assertIsNone(state["jobs"][1]["priority"])
        self.assertEqual(state["jobs"][1]["note"], "保留")
        self.assertEqual(self.client.get("/api/insights").json()["samples"], 1)
        for fmt in ("csv", "json", "xlsx", "report", "profile"):
            response = self.client.get("/api/export/"+fmt)
            self.assertEqual(response.status_code, 200)
            self.assertIn("attachment", response.headers["content-disposition"])
            if fmt == "xlsx":
                book = load_workbook(io.BytesIO(response.content), read_only=True)
                self.assertEqual(len(list(book["岗位"].rows)), 3)
                self.assertIn("行为日志", book.sheetnames)
                book.close()
            if fmt == "json":
                self.assertEqual(len(json.loads(response.content)["jobs"]), 2)
        self.post("actions", kind="undo")
        self.assertEqual(self.client.get("/api/insights").json()["samples"], 0)
        self.post("settings", round_id=2, blind=True)
        self.assertEqual(self.read()["progress"]["skipped"], [])

    def test_snapshot_confirmation_rollback_and_integrity(self):
        self.load()
        name = self.post("backup")["name"]
        self.post("actions", kind="favorite", ids=[1])
        for payload in ({"name": name}, {"name": "../foreign.sqlite3", "confirm": True}):
            response = self.client.post("/api/restore", json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 400)
            self.assertTrue(self.read()["jobs"][0]["favorite"])
        undo = self.post("restore", name=name, confirm=True)["saved"]
        self.assertFalse(self.read()["jobs"][0]["favorite"])
        self.assertEqual(len(self.read()["backups"]), 2)
        self.post("restore", name=undo, confirm=True)
        self.assertTrue(self.read()["jobs"][0]["favorite"])
        with database.session() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_v1_archive_upgrade_does_not_overwrite_review(self):
        self.example = xlsx(["学校", "岗位名称", "当前申请情况"],
                            ["示例学校", "主题A", "已收到拒信"], ["示例学校", "主题B", "已归档"],
                            ["示例学校", "主题C", "已归档"], sheet="已归档")
        self.load()
        with database.session(True) as db:
            db.execute("DROP TABLE pool_runs")
            db.execute("ALTER TABLE jobs DROP COLUMN milestones")
            db.execute("ALTER TABLE jobs DROP COLUMN track")
            db.execute("PRAGMA user_version=1")
            db.execute("UPDATE jobs SET application='未申请', touched=(id=3)")
        database.init_db()
        self.assertEqual([job["application"] for job in self.read()["jobs"]],
                         ["已收到拒信", "待核实", "未申请"])

    def test_v2_snapshot_restore_preserves_history_and_migrates_only_once(self):
        self.load()
        self.post("actions", kind="keep", ids=[1, 2])
        self.post("actions", kind="compare", ids=[1, 2], result="right")
        with database.session(True) as db:
            db.execute("DROP TABLE pool_runs")
            db.execute("ALTER TABLE jobs DROP COLUMN milestones")
            db.execute("ALTER TABLE jobs DROP COLUMN track")
            db.execute("PRAGMA user_version=2")
            events = [tuple(r) for r in db.execute("SELECT * FROM events ORDER BY id")]
        name = self.post("backup")["name"]
        database.init_db()
        self.post("actions", kind="edit", ids=[1], fields={"track":"lead", "milestones":[]})
        before = self.post("restore", name=name, confirm=True)["saved"]
        database.init_db()
        state = self.read()
        self.assertEqual(state["progress"]["rated_pairs"], [[1, 2]])
        self.assertEqual(state["jobs"][0]["track"], "auto")
        self.assertIsNone(state["jobs"][0]["milestones"])
        self.assertEqual(state["jobs"][1]["interest_estimate"], 60)
        with database.session() as db:
            self.assertEqual([tuple(r) for r in db.execute("SELECT * FROM events ORDER BY id")], events)
        self.post("restore", name=before, confirm=True)
        self.assertEqual(self.read()["jobs"][0]["milestones"], [])
        self.assertEqual(self.read()["jobs"][0]["effective_track"], "lead")

    def test_track_override_and_milestones_keep_source_and_priority_independent(self):
        self.load()
        with database.session(True) as db:
            db.execute("UPDATE jobs SET data=json_set(data,'$.source_status','导师线索') WHERE id=1")
        def change(**fields):
            return self.post("actions", kind="edit", ids=[1], fields=fields)["jobs"][0]
        lead = change(interest=8)
        self.assertEqual(lead["effective_track"], "lead")
        self.assertIsNone(lead["priority"])
        self.assertIsNotNone(change(track="open")["priority"])
        self.assertIsNone(change(track="paused")["priority"])
        node = {"kind": "导师", "date": "01-19", "note": "待核"}
        self.assertIsNone(change(track="open", milestones=[node])["priority"])
        detail = self.client.get("/api/jobs/1").json()
        self.assertEqual(detail["inferred_nodes"][0]["date"], "2099-01-10")
        self.assertEqual(detail["deadline_nodes"], [node])
        self.assertIsNotNone(change(milestones=None)["priority"])
        self.assertEqual(change(track="auto")["effective_track"], "lead")

    def test_invalid_updates_roll_back(self):
        self.load()
        old = self.read()
        for path, payload in [
            ("settings", {"priority": [0, 0, 10]}),
            ("actions", {"kind":"edit", "ids":[1,2], "fields":{"plan":"x","milestones":[{"kind":"申请","date":"04-31"}]}}),
            ("actions", {"kind": "edit", "ids": [1,2], "fields": {"interest": 11}}),
            ("actions", {"kind": "edit", "ids": [1,2], "fields": {"note": "未提交"}, "tag_ids":[999]})
        ]:
            response = self.client.post("/api/"+path, json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(old, self.read())

    def test_priority_keeps_unknowns_and_excludes_closed_jobs(self):
        def priority(weights=(50, 30, 20), **extra):
            job = dict({"interest": 8, "score": 9, "deadline": "2026-12-14"}, **extra)
            annotate(job, weights, date(2026, 12, 14))
            return job["priority"]
        self.assertEqual(priority(), 8.7)
        self.assertEqual(priority(interest=0), 4.7)
        self.assertIsNone(priority(interest=None))
        self.assertIsNone(priority(deadline=None))
        self.assertIsNone(priority(deadline="2026-12-13"))
        self.assertIsNone(priority(eligible=0))
        self.assertEqual(priority((100,0,0), deadline=None, score=None), 8)
        self.assertEqual(priority(deadlines=["2026-12-01", "2026-12-14"]), 8.7)
