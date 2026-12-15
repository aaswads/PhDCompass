"""Pool lifecycle through FastAPI, with a disposable database and an offline runner."""

import io
import json
import sqlite3
import threading
import time
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import database
from app.main import app
from app.services import pool, pool_import


def candidate(code, **changes):
    today = date.today()
    item = {
        "school": "Example Test University",
        "title": f"PhD position in {code}",
        "description": f"Funded doctoral research on {code} in a test laboratory.",
        "external_id": f"TEST-{code}",
        "country": "荷兰",
        "advisor": "Example Lab",
        "direction": "Learning Sciences",
        "methods": "User Experiments",
        "funding": "Fully funded PhD position for 4 years",
        "deadline": (today + timedelta(days=45)).isoformat(),
        "language": "English",
        "url": f"https://example.test/vacancies/{code}",
        "score": 8.5,
        "reason": "研究内容包含用户实验",
        "evidence": "Applications are now open for this funded PhD position. 该岗位正在接受申请。",
        "checked_at": today.isoformat(),
        "eligibility": "Master's in engineering",
        "status": "open",
    }
    return {**item, **changes}


class PoolApiTests(unittest.TestCase):
    headers = {"X-Compass": "local"}

    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(temp) / "data" / "trial.sqlite3"))
        self.manifest = [dict(id=name, name=name, ready=True, fingerprint="abcdef123456")
                         for name in ("phd-radar", "euro-phd", "phd-compass")]
        self.skills = self.enterContext(patch.object(
            pool.search_skills, "load", return_value=(self.manifest, "SEARCH_RULES_ONLY")
        ))
        self.check = self.enterContext(patch.object(
            pool.runner, "check", return_value={"ready": True, "version": "1", "message": "ok"}
        ))
        self.runner = self.enterContext(patch.object(
            pool.runner, "run", return_value={"summary": "", "candidates": []}
        ))
        self.verify = self.enterContext(patch.object(
            pool.runner, "verify", side_effect=lambda candidates, focus, cancel, progress: candidates
        ))
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1"))

    def overview(self):
        response = self.client.get("/api/pool")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def state(self):
        response = self.client.get("/api/state")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def post(self, path, **payload):
        response = self.client.post("/api/pool/" + path, json=payload, headers=self.headers)
        self.assertIn(response.status_code, (200, 201, 202), response.text)
        return response.json()

    def rejected(self, path, **payload):
        response = self.client.post("/api/pool/" + path, json=payload, headers=self.headers)
        self.assertIn(response.status_code, (400, 404, 409, 422), response.text)

    def wait_for(self, run_id, status):
        """Wait only for the in-process worker. Report its last message on timeout."""
        deadline = time.monotonic() + 5
        while True:
            run = next(r for r in self.overview()["runs"] if r["id"] == run_id)
            if run["status"] == status:
                return run
            if run["status"] not in ("queued", "running", "verifying") or time.monotonic() >= deadline:
                self.fail(f'Expected {status}, got {run["status"]}: {run["message"]}')
            time.sleep(0.01)

    def search(self, *items):
        self.runner.return_value = {"summary": "测试结果", "candidates": list(items)}
        run = self.post("start", limit=len(items), focus="学习科学")
        result = self.wait_for(run["id"], "imported")
        accepted = [i for i, row in enumerate(result["items"]) if row["status"] == "new"]
        self.assertEqual(result["imported_indices"], accepted)
        self.assertEqual(result["counts"]["new"], len(accepted))
        self.assertEqual(result["imported"], len(accepted))
        return result

    def assert_no_manual_import(self, run_id):
        response = self.client.post(f"/api/pool/{run_id}/import", headers=self.headers,
                                    json={"indices": [0], "confirm": True})
        self.assertIn(response.status_code, (404, 405), response.text)

    def test_local_header_and_start_bounds(self):
        overview = self.overview()
        self.assertTrue(overview["codex"]["ready"])
        self.assertIn("context", overview)
        self.assertEqual(overview["runs"], [])
        for path in ("start", "1/import", "1/cancel"):
            with self.subTest(path=path):
                res = self.client.post("/api/pool/" + path, json={"limit": 3, "focus": ""})
                self.assertEqual(res.status_code, 403)
        for limit, focus in [(0, ""), (16, ""), (1, "测" * 1201)]:
            with self.subTest(limit=limit, length=len(focus)):
                self.rejected("start", limit=limit, focus=focus)
        self.assertFalse(self.overview()["runs"])
        self.runner.assert_not_called()

    def test_unavailable_runner_never_starts_work(self):
        self.check.return_value = {"ready": False, "version": "", "message": "测试环境不可用"}
        self.assertFalse(self.overview()["codex"]["ready"])
        self.rejected("start", limit=1, focus="")
        self.runner.assert_not_called()
        self.assertFalse(self.state()["jobs"])

    def test_joint_mode_blocks_missing_rules_without_fallback_or_path_overrides(self):
        self.rejected("start", mode="other")
        self.rejected("start", mode="skills", rules="override")
        self.skills.return_value = ([dict(row, ready=False) for row in self.manifest], "")
        self.rejected("start", mode="skills")
        self.assertEqual(self.overview()["runs"], [])
        self.runner.assert_not_called()
        legacy = self.search(candidate("Standard"))
        self.assertEqual((legacy["mode"], legacy["skills"]), ("standard", []))

    def test_joint_search_retains_rules_for_recheck_without_saving_prompt(self):
        self.runner.return_value = dict(summary="", candidates=[candidate("Example", status="uncertain")])
        self.verify.side_effect = None
        self.verify.return_value = [candidate("Example", skill_checks="博士岗位 · 官方公告")]
        task = self.post("start", mode="skills", limit=1)
        run = self.wait_for(task["id"], "imported")
        ctx = self.runner.call_args.args[0]
        self.assertEqual(ctx["_skill_rules"], "SEARCH_RULES_ONLY")
        self.assertIs(ctx, self.verify.call_args.kwargs["context"])
        self.assertEqual(run["mode"], "skills")
        self.assertEqual(run["skills"], self.manifest)
        self.assertEqual(run["imported"], 1)
        self.skills.return_value = ([], "")
        response = self.client.get("/api/pool/" + run["id"])
        self.assertEqual(response.json(), run)
        self.assertNotIn("SEARCH_RULES_ONLY", response.text)
        with database.session() as db:
            self.assertNotIn("SEARCH_RULES_ONLY", db.execute("select context from pool_runs").fetchone()[0])
            job = json.loads(db.execute("select data from jobs").fetchone()[0])
            self.assertIn("博士岗位", str(job["raw"]))
        self.assertEqual(self.overview()["runs"][0]["skills"], self.manifest)

    def test_joint_refill_replaces_exclusions_with_one_verified_new_job(self):
        self.runner.return_value = dict(summary="", candidates=[candidate("Ineligible", status="excluded"),
                                                                candidate("Lab", status="lead")])
        self.verify.side_effect = None
        self.verify.return_value = [candidate("Alternative", skill_checks="博士岗位 · 官方公告")]
        task = self.post("start", mode="skills", limit=2, refill=True)
        run = self.wait_for(task["id"], "imported")
        self.assertEqual(self.verify.call_args.args[0], [])
        self.assertEqual(self.verify.call_args.kwargs["gap"], 2)
        self.assertIs(self.verify.call_args.kwargs["context"], self.runner.call_args.args[0])
        self.assertEqual(run["imported_indices"], [2])
        self.assertEqual(run["counts"]["review"], 2)
        self.assertEqual(len(self.state()["jobs"]), 1)

    def test_only_one_running_task_cancel_discards_late_results(self):
        entered, finished = threading.Event(), threading.Event()
        observed = {}

        def run(context, focus, limit, cancel, progress):
            observed.update(context=context, focus=focus, limit=limit, cancel=cancel)
            progress(3)
            entered.set()
            # Emulate a result racing with the cancellation request.
            cancel.wait(timeout=5)
            finished.set()
            return {"summary": "延迟返回", "candidates": [candidate("Late")]}

        self.runner.side_effect = run
        task = self.post("start", limit=15, focus="学习效果")
        run_id = task["id"]
        self.assertTrue(entered.wait(timeout=4), "Mock search did not start")
        try:
            self.assertIsInstance(observed["cancel"], threading.Event)
            self.assertEqual((observed["focus"], observed["limit"]), ("学习效果", 15))
            active = self.wait_for(run_id, "running")
            self.assertEqual(active["searches"], 3)
            self.rejected("start", limit=1, focus="第二次")
            self.assert_no_manual_import(run_id)
            self.assertEqual(len(self.overview()["runs"]), 1)
            self.runner.assert_called_once()
        finally:
            self.post(f"{run_id}/cancel")
            self.assertTrue(finished.wait(timeout=4))
        self.assertTrue(observed["cancel"].is_set())
        cancelled = self.wait_for(run_id, "cancelled")
        self.assertFalse(cancelled["items"])
        self.assert_no_manual_import(run_id)
        self.verify.assert_not_called()
        self.assertFalse(self.state()["jobs"])

    def test_runner_failure_and_empty_retry_are_distinct(self):
        self.runner.side_effect = ValueError("测试检索失败")
        task = self.post("start", limit=1, focus="")
        failed = self.wait_for(task["id"], "failed")
        self.assertIn("测试检索失败", failed["message"])
        self.assert_no_manual_import(task["id"])
        self.runner.side_effect = None
        retry = self.post("start", limit=1, focus="其他方向")
        empty = self.wait_for(retry["id"], "empty")
        self.assertNotEqual(retry["id"], task["id"])
        self.assertEqual(empty["items"], [])
        self.assertEqual(empty["imported"], 0)
        self.assertEqual(len(self.overview()["runs"]), 2)
        self.assertFalse(self.state()["batches"])
        self.assertFalse(self.state()["jobs"])
        self.verify.assert_not_called()

    def test_restart_marks_an_interrupted_run_failed_without_replaying_it(self):
        with database.session(True) as db:
            stamp = database.now()
            db.execute("""INSERT INTO pool_runs
                (id,batch,created_at,updated_at,status,message,target,focus,context)
                VALUES ('run-test','batch-test',?,?,'running','test',1,'','{}')""",
                       (stamp, stamp))
        with TestClient(app, base_url="http://127.0.0.1") as restarted:
            response = restarted.get("/api/pool")
            self.assertEqual(response.status_code, 200, response.text)
            run, = response.json()["runs"]
            self.assertEqual(run["id"], "run-test")
            self.assertEqual(run["status"], "failed")
            self.assertTrue(run["message"])
        self.runner.assert_not_called()
        self.verify.assert_not_called()
        self.assertFalse(self.state()["jobs"])

    def test_restore_pre_pool_backup_migrates_jobs_without_search(self):
        path = database.DB_PATH.parent.parent / "backups" / "compass-0000-abcd.sqlite3"
        path.parent.mkdir(exist_ok=True)
        with closing(sqlite3.connect(path)) as old, old:
            for migration in database.MIGRATIONS[:3]:
                old.executescript(migration)
            old.execute("PRAGMA user_version=3")
            stamp = database.now()
            old.execute("""INSERT INTO jobs(data,created_at,updated_at,state,favorite,note,touched)
                           VALUES (?,?,?,'shortlist',1,'旧库人工评价',1)""",
                        (database.dump(candidate("Legacy")), stamp, stamp))
        restored = self.client.post("/api/restore", headers=self.headers,
                                    json={"name": path.name, "confirm": True})
        self.assertEqual(restored.status_code, 200, restored.text)
        old_job, = self.state()["jobs"]
        self.assertEqual((old_job["note"], old_job["favorite"]), ("旧库人工评价", 1))
        self.assertEqual(self.overview()["runs"], [])
        self.runner.assert_not_called()
        self.verify.assert_not_called()
        run = self.search(candidate("Legacy"), candidate("Fresh"))
        self.assertEqual(run["counts"]["duplicate"], 1)
        self.assertEqual(run["imported_indices"], [1])
        self.assertEqual(len(self.state()["jobs"]), 2)

    def test_legacy_preview_is_read_only_and_not_replayed_after_restore(self):
        with database.session(True) as db:
            stamp = database.now()
            candidates = [candidate("Legacy")]
            items = pool_import.preview(db, candidates, "mock-batch", date.today())["items"]
            db.execute("""INSERT INTO pool_runs
                (id,batch,created_at,updated_at,status,message,target,focus,context,candidates,items)
                VALUES ('old-run','mock-batch',?,?,'preview','旧版预览',1,'','{}',?,?)""",
                       (stamp, stamp, database.dump(candidates), database.dump(items)))
        snapshot = self.client.post("/api/backup", headers=self.headers)
        self.assertEqual(snapshot.status_code, 200, snapshot.text)
        restored = self.client.post("/api/restore", headers=self.headers,
                                    json={"name": snapshot.json()["name"], "confirm": True})
        self.assertEqual(restored.status_code, 200, restored.text)
        old, = self.overview()["runs"]
        self.assertEqual(old["id"], "old-run")
        self.assertEqual(old["imported"], 0)
        self.assertEqual(old["items"][0]["title"], candidates[0]["title"])
        self.assert_no_manual_import(old["id"])
        self.assertFalse(self.state()["jobs"])
        self.assertFalse(self.state()["batches"])
        self.runner.assert_not_called()
        self.verify.assert_not_called()

    def test_requested_limit_caps_automatic_import_and_completed_run_cannot_be_cancelled(self):
        self.runner.return_value = {"summary": "两条模拟岗位",
                                    "candidates": [candidate("Vision"), candidate("Ergonomics")]}
        task = self.post("start", limit=1, focus="")
        run = self.wait_for(task["id"], "imported")
        self.assertEqual(run["limit"], 1)
        self.assertEqual(len(run["items"]), 1)
        self.assertEqual(run["items"][0]["title"], candidate("Vision")["title"])
        self.rejected(f'{run["id"]}/cancel')
        self.assertEqual(self.wait_for(run["id"], "imported")["imported"], 1)
        self.assertEqual(len(self.state()["jobs"]), 1)
        self.verify.assert_not_called()

    def test_all_eligible_jobs_import_once_without_a_confirmation_step(self):
        first, second = candidate("Education"), candidate("Robotics")
        task = self.search(first, second)
        self.assertEqual(task["imported_indices"], [0, 1])
        self.assertEqual(task["counts"], dict(new=2, review=0, duplicate=0, expired=0))
        self.assertEqual(task["summary"], "测试结果")
        self.verify.assert_not_called()
        state = self.state()
        self.assertEqual(len(state["batches"]), 1)
        self.assertEqual(len(state["jobs"]), 2)
        for job, item in zip(state["jobs"], (first, second)):
            self.assertEqual(job["title"], item["title"])
            self.assertEqual(job["url"], item["url"])
            self.assertEqual(job["score"], item["score"])
            self.assertEqual(job["state"], "pending")
            self.assertEqual(job["source"], "Codex")
            self.assertEqual(job["search_batch"], task["batch"])
        self.assert_no_manual_import(task["id"])
        self.assertEqual(self.state()["jobs"], state["jobs"])
        self.assertEqual(self.state()["batches"], state["batches"])

    def test_one_followup_only_for_incomplete_items_preserves_indices_and_xlsx(self):
        known = candidate("Known")
        self.search(known)
        past = (date.today() - timedelta(days=1)).isoformat()
        valid = candidate("Education")
        unresolved = candidate("Robotics", evidence="未核实")
        verified = candidate("Ergonomics")
        seen = []

        def supplement(candidates, focus, cancel, progress):
            seen.extend(c["title"] for c in candidates)
            progress(1)
            return [unresolved, verified]

        self.verify.side_effect = supplement
        run = self.search(known, unresolved, candidate("Closed", deadline=past), valid,
                          candidate("Ergonomics", evidence="未核实"))
        self.verify.assert_called_once()
        self.assertEqual(seen, [unresolved["title"], verified["title"]])
        self.assertEqual(run["counts"], dict(duplicate=1, expired=1, review=1, new=2))
        self.assertEqual(run["imported_indices"], [3, 4])
        self.assertEqual([r["status"] for r in run["items"]],
                         ["duplicate", "review", "expired", "new", "new"])
        self.assertEqual({j["title"] for j in self.state()["jobs"]},
                         {i["title"] for i in (known, valid, verified)})
        self.assertEqual(len(self.state()["batches"]), 2)
        response = self.client.get(f'/api/pool/{run["id"]}/xlsx')
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response.headers["content-disposition"])
        book = load_workbook(io.BytesIO(response.content), read_only=True)
        try:
            rows = list(book.active.values)
            title = rows[0].index("岗位名称")
            self.assertEqual([r[title] for r in rows[1:]], [valid["title"], verified["title"]])
        finally:
            book.close()

    def test_followup_progress_is_added_to_the_search_total(self):
        verifying, release = threading.Event(), threading.Event()

        def run(context, focus, limit, cancel, progress):
            progress(2)
            progress(5)
            return {"summary": "需要核验", "candidates": [candidate("Vision", evidence="未核实")]}

        def verify(candidates, focus, cancel, progress):
            progress(1)
            progress(3)
            verifying.set()
            release.wait(timeout=5)
            return [candidate("Vision")]

        self.runner.side_effect = run
        self.verify.side_effect = verify
        run_id = self.post("start", limit=1, focus="模拟")["id"]
        try:
            self.assertTrue(verifying.wait(timeout=4))
            current = self.wait_for(run_id, "running")
            self.assertEqual(current["searches"], 8)
            self.assertFalse(self.state()["jobs"])
        finally:
            release.set()
        task = self.wait_for(run_id, "imported")
        self.assertEqual(task["searches"], 8)
        self.assertEqual(task["imported"], 1)
        self.verify.assert_called_once()

    def test_archived_duplicate_with_uncertain_evidence_skips_verification(self):
        source = candidate("Archived")
        self.search(source)
        job_id = self.state()["jobs"][0]["id"]
        rejected = self.client.post("/api/actions", headers=self.headers, json={
            "kind": "reject", "ids": [job_id], "reasons": ["研究方法不符合偏好"]
        })
        self.assertEqual(rejected.status_code, 200, rejected.text)
        before = self.state()
        self.assertEqual(before["jobs"][0]["state"], "archived")
        second = self.search(candidate("Archived", evidence="未核实", status="uncertain"))
        self.assertEqual(second["counts"]["duplicate"], 1)
        self.assertEqual(second["imported"], 0)
        self.assertNotIn("recheck", second["items"][0])
        self.assertEqual(second["items"][0]["existing_state"], "archived")
        self.verify.assert_not_called()
        self.assertEqual(self.state()["jobs"], before["jobs"])
        self.assertEqual(self.state()["batches"], before["batches"])

    def test_existing_and_expired_candidates_are_not_researched_and_never_replace_data(self):
        source = candidate("Known")
        self.search(source)
        job_id = self.state()["jobs"][0]["id"]
        for action in [dict(kind="favorite"), dict(kind="edit", fields={"note": "保留", "interest": 9})]:
            response = self.client.post("/api/actions", headers=self.headers, json={"ids": [job_id], **action})
            self.assertEqual(response.status_code, 200, response.text)
        before = self.state()
        run = self.search(candidate("Known", description="不应覆盖", score=1),
                          candidate("Closed", deadline=(date.today() - timedelta(days=1)).isoformat()))
        self.assertEqual(run["counts"], dict(duplicate=1, expired=1, review=0, new=0))
        self.assertEqual(run["imported"], 0)
        self.verify.assert_not_called()
        self.assertEqual(self.state()["jobs"], before["jobs"])
        self.assertEqual(self.state()["batches"], before["batches"])

    def test_pending_only_remains_in_history_and_can_be_resolved_in_a_future_search(self):
        result = self.search(candidate("Unclear", evidence="未核实"))
        self.assertEqual(result["counts"]["review"], 1)
        self.assertEqual(result["imported"], 0)
        self.assertFalse(self.state()["jobs"])
        self.assertFalse(self.state()["batches"])
        self.assert_no_manual_import(result["id"])
        retry = self.search(candidate("Unclear"))
        self.assertEqual(retry["imported"], 1)
        self.assertEqual(self.wait_for(result["id"], "imported")["imported"], 0)
        self.assertEqual(len(self.state()["jobs"]), 1)
        self.verify.assert_called_once()

    def test_verification_failure_does_not_block_eligible_jobs(self):
        self.verify.side_effect = ValueError("模拟核验暂不可用")
        result = self.search(candidate("Unclear", evidence="未核实"), candidate("Safety"))
        self.verify.assert_called_once()
        self.assertEqual(result["imported_indices"], [1])
        self.assertEqual(result["items"][0]["status"], "review")
        self.assertTrue(result["items"][0]["message"])
        self.assertEqual([job["title"] for job in self.state()["jobs"]], [candidate("Safety")["title"]])

    def test_conflicting_sources_need_verification_before_import(self):
        first = candidate("Cognition")
        conflict = candidate("Cognition", deadline=(date.today() + timedelta(days=60)).isoformat())
        run = self.search(first, conflict, candidate("Computing"))
        self.verify.assert_called_once()
        self.assertEqual(run["counts"]["review"], 2)
        self.assertEqual(run["imported_indices"], [2])
        self.assertEqual(len(self.state()["jobs"]), 1)

    def test_cancel_during_followup_discards_the_whole_batch(self):
        entered, finished = threading.Event(), threading.Event()

        def verify(candidates, focus, cancel, progress):
            entered.set()
            cancel.wait(timeout=5)
            finished.set()
            return [candidate("Confirmed")]

        self.verify.side_effect = verify
        self.runner.return_value = {"summary": "模拟核验", "candidates": [
            candidate("Eligible"), candidate("Confirmed", evidence="未核实")
        ]}
        run_id = self.post("start", limit=2, focus="")["id"]
        self.assertTrue(entered.wait(timeout=4))
        try:
            self.assertIn(self.overview()["runs"][0]["status"], ("running", "verifying"))
            self.assertFalse(self.state()["jobs"])
            self.rejected("start", limit=1, focus="第二次")
        finally:
            self.post(f"{run_id}/cancel")
            self.assertTrue(finished.wait(timeout=4))
        result = self.wait_for(run_id, "cancelled")
        self.assertEqual(result["imported"], 0)
        self.assertFalse(self.state()["jobs"])
        self.assertFalse(self.state()["batches"])

    def test_import_during_followup_is_rechecked_inside_final_transaction(self):
        entered, release = threading.Event(), threading.Event()
        concurrent = candidate("Concurrent")

        def verify(candidates, focus, cancel, progress):
            entered.set()
            release.wait(timeout=5)
            return [candidate("Confirmed")]

        self.verify.side_effect = verify
        self.runner.return_value = {"summary": "模拟并发", "candidates": [
            concurrent, candidate("Confirmed", evidence="未核实")
        ]}
        run_id = self.post("start", limit=2, focus="")["id"]
        self.assertTrue(entered.wait(timeout=4))
        try:
            content = pool_import.workbook([concurrent], "local-test")
            imported = self.client.post("/api/import", headers=self.headers,
                                        files={"file": ("trial.xlsx", content)}, data={"commit": "true"})
            self.assertEqual(imported.status_code, 200, imported.text)
            job_id = self.state()["jobs"][0]["id"]
            saved = self.client.post("/api/actions", headers=self.headers, json={
                "kind": "edit", "ids": [job_id], "fields": {"note": "临时库的人工备注"}
            })
            self.assertEqual(saved.status_code, 200, saved.text)
            before = self.state()["jobs"][0]
        finally:
            release.set()
        result = self.wait_for(run_id, "imported")
        self.assertEqual(result["counts"]["duplicate"], 1)
        self.assertEqual(result["imported_indices"], [1])
        jobs = self.state()["jobs"]
        self.assertEqual(len(jobs), 2)
        self.assertEqual(next(j for j in jobs if j["id"] == job_id), before)
        self.assertEqual(len(self.state()["batches"]), 2)

    def test_search_context_uses_preferences_and_leaves_job_details_local(self):
        source = candidate("PrivateFixture")
        self.search(source)
        job_id = self.state()["jobs"][0]["id"]
        update = self.client.post("/api/actions", headers=self.headers, json={
            "kind": "edit", "ids": [job_id],
            "fields": {"note": "PRIVATE_NOTE_47", "plan": "PRIVATE_PLAN_48"},
        })
        self.assertEqual(update.status_code, 200, update.text)
        explicit = dict(interests="HCI", hard="带薪", soft="医疗", avoid="教育")
        options = self.client.post("/api/settings", headers=self.headers, json={
            "explicit": explicit, "strategy": [60, 25, 15],
        })
        self.assertEqual(options.status_code, 200, options.text)
        context = self.overview()["context"]
        self.assertEqual(context["explicit"], explicit)
        self.assertEqual(context["strategy"], [60, 25, 15])
        self.assertEqual(context["total"], 1)
        observed = {}

        def run(context, focus, limit, cancel, progress):
            observed["context"] = context
            return {"summary": "模拟检索", "candidates": [candidate("Public", evidence="未核实")]}

        def verify(candidates, focus, cancel, progress, *, context):
            observed["followup"] = {"candidates": candidates, "focus": focus, "context": context}
            return candidates

        self.runner.side_effect = run
        self.verify.side_effect = verify
        next_task = self.post("start", limit=1, focus="VR")
        self.wait_for(next_task["id"], "imported")
        self.verify.assert_called_once()
        sent = json.dumps(observed["context"], ensure_ascii=False)
        followup = json.dumps(observed["followup"], ensure_ascii=False)
        for token in ("HCI", "带薪", "医疗"):
            self.assertIn(token, sent)
        self.assertIn("带薪", followup)
        for token in ("PRIVATE_NOTE_47", "PRIVATE_PLAN_48", source["title"], source["url"]):
            self.assertNotIn(token, sent)
            self.assertNotIn(token, followup)

    def test_previous_repeats_promote_recent_postings_without_sending_history(self):
        known = [candidate(code) for code in ("Known", "KnownAgain", "Third")]
        self.search(*known)
        self.assertFalse(self.overview()["context"]["fresh"])
        self.search(*known)
        self.assertTrue(self.overview()["context"]["fresh"])
        self.search(candidate("New"))
        ctx = self.runner.call_args.args[0]
        self.assertTrue(ctx["fresh"])
        for item in known:
            self.assertNotIn(item["title"], json.dumps(ctx))
            self.assertNotIn(item["url"], json.dumps(ctx))

    def test_one_shared_turn_verifies_and_replaces_duplicates_within_limit(self):
        known = candidate("Previous")
        self.search(known)
        old = self.state()["jobs"][0]
        uncertain = candidate("Vision", status="uncertain")
        first = [known, uncertain, candidate("Systems")]
        self.runner.return_value = {"summary": "first", "candidates": first}

        def more(candidates, focus, cancel, progress, *, context, exclude, gap):
            self.assertEqual(candidates, [uncertain])
            self.assertEqual(focus, "模拟要求")
            self.assertEqual(exclude, first)
            self.assertEqual(gap, 1)
            progress(2)
            return [candidate("Vision"), candidate("Ergonomics")]

        self.verify.side_effect = more
        task = self.post("start", limit=3, focus="模拟要求", refill=True)
        result = self.wait_for(task["id"], "imported")
        self.verify.assert_called_once()
        self.assertEqual(result["imported_indices"], [1, 2, 3])
        self.assertEqual(result["counts"], dict(new=3, duplicate=1, expired=0, review=0))
        self.assertEqual(result["supplement"], dict(requested=1, returned=1, checked=1, failed=False))
        self.assertEqual(len(self.state()["jobs"]), 4)
        self.assertEqual(self.state()["jobs"][0], old)
        self.assertEqual(len(self.state()["batches"]), 2)
        p = self.client.get('/api/insights').json()
        self.assertEqual(p["batches"]["items"][0]["new"], 3)
        self.assertEqual(p["batches"]["items"][0]["returned"], 4)
        self.assertEqual(len(p["ranking"]), 4)

    def test_repeated_supplement_stops_without_creating_an_import(self):
        known = candidate("Existing")
        self.search(known)
        self.verify.side_effect = None
        self.verify.return_value = [known]
        task = self.post("start", limit=1, refill=True)
        result = self.wait_for(task["id"], "imported")
        self.assertEqual(result["counts"]["duplicate"], 2)
        self.assertEqual(result["imported"], 0)
        self.assertEqual(len(self.state()["batches"]), 1)
        self.verify.assert_called_once()
        self.assertEqual(self.verify.call_args.args[0], [])

    def test_empty_and_failed_refill_never_discard_first_pass_or_exceed_cap(self):
        self.rejected("start", limit=1, refill="true")
        self.verify.side_effect = ValueError("查询出错")
        self.runner.return_value = dict(summary="", candidates=[candidate("Education")])
        task = self.post("start", limit=2, refill=True)
        done = self.wait_for(task["id"], "imported")
        self.assertEqual(done["imported"], 1)
        self.assertTrue(done["supplement"]["failed"])
        self.runner.return_value = dict(summary="", candidates=[])
        self.verify.side_effect = None
        self.verify.return_value = [candidate("B"), candidate("C")]
        task = self.post("start", limit=1, refill=True)
        done = self.wait_for(task["id"], "empty")
        self.assertTrue(done["supplement"]["failed"])
        self.assertEqual(len(self.state()["jobs"]), 1)
        self.verify.return_value = [candidate("B")]
        task = self.post("start", limit=1, refill=True)
        done = self.wait_for(task["id"], "imported")
        self.assertEqual(done["imported_indices"], [0])
        self.assertEqual(len(self.state()["jobs"]), 2)

    def test_cancel_during_refill_discards_everything(self):
        entered = threading.Event()

        def supplement(candidates, focus, cancel, progress, **kwargs):
            entered.set()
            cancel.wait(3)
            return [candidate("Supplement")]

        self.verify.side_effect = supplement
        self.runner.return_value = dict(summary="", candidates=[candidate("First")])
        task = self.post("start", limit=2, refill=True)
        self.assertTrue(entered.wait(3))
        self.assertTrue(self.state()["poolActive"])
        self.post(f'{task["id"]}/cancel')
        pool.shutdown()
        self.assertFalse(self.state()["poolActive"])
        self.assertFalse(self.state()["jobs"])
        self.assertFalse(self.state()["batches"])
