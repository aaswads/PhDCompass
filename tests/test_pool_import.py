"""No model calls, network requests, shared databases or user files."""
from datetime import date, timedelta
from io import BytesIO
import json
import sqlite3
import unittest

from openpyxl import load_workbook

from app import database
from app.services import actions, excel_import
from app.services.pool_import import commit, preview, workbook


TODAY = date(2026, 12, 14)
BATCH = "Codex-20261214-1200-000001"


def candidate(**values):
    return {
        "school": "Synthetic University", "title": "Accessible interfaces in classrooms",
        "description": "Local test fixture", "external_id": "DEMO-1", "country": "测试",
        "advisor": "", "direction": "Education", "methods": "", "funding": "",
        "deadline": "2026-12-31", "language": "", "url": "https://campus.example/jobs/1",
        "score": 8.75, "reason": "示例", "evidence": "官方公告列明网申入口及提交要求。",
        "checked_at": "2026-12-14", "eligibility": "", "status": "open", **values,
    }


class PoolImportTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys=ON")
        for migration in database.MIGRATIONS:
            self.db.executescript(migration)
        actions.seed(self.db)
        self.db.commit()

    def snapshot(self):
        return list(self.db.iterdump())

    def apply(self, candidates, indices, today=TODAY):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return commit(self.db, candidates, BATCH, today, indices)

    def test_filter_without_mutating_inputs(self):
        candidates = [
            candidate(deadline="2026-12-14"), candidate(status="lead"), candidate(status="uncertain"),
            candidate(status="closed"), candidate(deadline="2026-12-13"),
            candidate(deadline="unknown"), candidate(deadline="2027-02-29"),
            candidate(deadline="rolling", evidence="导师主页"), candidate(evidence=""),
            candidate(checked_at="2026-12-15"), candidate(checked_at="2026-2-3"),
            candidate(evidence="仅供套磁，待核实是否开放申请"), candidate(score=10.01),
            candidate(evidence="The position has been filled"), candidate(evidence="Not accepting applications"),
            candidate(evidence="No clear application route"), candidate(score=False),
            candidate(deadline="rolling", evidence="Applications open until filled",
                      external_id="DEMO-2", url="https://campus.example/jobs/2", title="Robotics and care"),
        ]
        before = self.snapshot()
        result = preview(self.db, candidates, BATCH, TODAY)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(candidates[0]["status"], "open")
        self.assertEqual(result["items"][1]["source_status"], "lead")
        self.assertEqual(result["counts"], dict(new=2, expired=3, duplicate=0, review=13))
        self.assertEqual([row["index"] for row in result["items"] if row["status"] == "new"], [0, 17])
        with self.assertRaises(ValueError):
            self.apply(candidates, [0, 2])
        self.assertEqual(self.snapshot(), before)
        with self.assertRaises(ValueError):
            self.apply(candidates, [0], TODAY + timedelta(days=1))
        self.assertEqual(self.snapshot(), before)

    def test_placeholder_identity_or_path_is_not_an_open_vacancy(self):
        for item in [candidate(title="待审核"), candidate(school="待复核"), candidate(evidence="申请入口待审核")]:
            self.assertEqual(preview(self.db, [item], BATCH, TODAY)["items"][0]["status"], "review")

    def test_invalid_data_and_links_are_never_activated(self):
        candidates = [candidate(url=url) for url in [
            "", "javascript:alert(1)", "file:///local", "http://localhost/path",
            "https://campus.example", "http://127.0.0.1/job", "https://campus.example:abc/jobs",
            "https://a.example@campus.example/jobs/1", "https://campus.example/path with spaces",
        ]]
        candidates.extend([None, {"status": "open"}, candidate(score=float("nan")),
                           candidate(country=123), candidate(reason="\x01"), candidate(school=" ")])
        result = preview(self.db, candidates, BATCH, TODAY)
        self.assertEqual(result["counts"]["review"], len(candidates))
        self.assertTrue(all(item["recheck"] is False for item in result["items"]))
        json.dumps(result, allow_nan=False)
        with self.assertRaises(ValueError):
            workbook(result["items"], BATCH)

    def test_submitted_values_are_literals_and_round_trip_with_exact_mapping(self):
        source = candidate(title="=2+3", description="#REF!", score=None, reason="+SUM(1,2)",
                           url="https://campus.example/jobs/?id=125&ref=site#heading")
        output = workbook([source], BATCH)
        wb = load_workbook(BytesIO(output))
        self.addCleanup(wb.close)
        self.assertEqual(wb.sheetnames, ["新增岗位"])
        self.assertEqual(wb.active.max_row, 2)
        self.assertFalse(any(c.data_type in ("f", "e") for row in wb.active.rows for c in row))
        row = {c.value: wb.active.cell(2, c.column) for c in wb.active[1]}
        self.assertEqual(row["岗位链接"].hyperlink.target, source["url"])
        self.assertEqual(row["招生证据"].value, source["evidence"])
        self.assertIsNone(row["AI 匹配度"].value)
        job, = excel_import.run(self.db, output, "increment.xlsx")["samples"]
        self.assertEqual(job["title"], source["title"])
        self.assertEqual(job["source"], "Codex")
        self.assertEqual(job["search_batch"], BATCH)
        self.assertEqual(job["deadline_text"], source["deadline"])
        self.assertEqual(job["url"], source["url"])
        self.assertEqual(job["reason"], source["reason"])
        self.assertIsNone(job["score"])

    def test_batch_duplicates_and_shared_links(self):
        other = candidate(title="An unrelated project", external_id="DEMO-2",
                          url="http://www.campus.example/jobs/1/?utm_source=campaign#section")
        same = candidate(description="Another version", score=0)
        result = preview(self.db, [candidate(), same], BATCH, TODAY)
        self.assertEqual([r["status"] for r in result["items"]], ["new", "duplicate"])
        result = preview(self.db, [candidate(), other], BATCH, TODAY)
        self.assertEqual(result["counts"]["review"], 2)
        self.assertEqual([item["recheck"] for item in result["items"]], [False, False])
        with self.assertRaises(ValueError):
            self.apply([candidate(), other], [0])
        self.assertEqual(self.db.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)

    def test_conflicting_deadlines_do_not_silently_pick_a_winner(self):
        items = [candidate(), candidate(deadline="2027-01-23")]
        result = preview(self.db, items, BATCH, TODAY)
        self.assertEqual(result["counts"]["review"], 2)
        self.assertEqual([item["recheck"] for item in result["items"]], [True, True])
        with self.assertRaises(ValueError):
            self.apply(items, [1])

    def test_similar_project_titles_can_have_distinct_official_numbers(self):
        items = [candidate(title=f"PhD position in {code}", url=f"https://campus.example/jobs/{code}",
                           external_id=code) for code in ("A", "B")]
        result = preview(self.db, items, BATCH, TODAY)
        self.assertEqual(result["counts"]["new"], 2)
        self.assertEqual(self.apply(items, [0, 1])["new"], 2)

    def test_stale_preview_and_selected_subset_do_not_change_existing_work(self):
        first = candidate()
        second = candidate(title="Solar energy in cities", school="School B",
                           external_id="", url="https://school.example/job/2", score=0)
        result = preview(self.db, [first, second], BATCH, TODAY)
        self.assertEqual(result["counts"]["new"], 2)
        report = self.apply([first, second], [0])
        self.assertEqual((report["new"], report["updated"], report["total"]), (1, 0, 1))
        self.db.execute("UPDATE jobs SET state='archived', note='人工备注', touched=1")
        self.db.commit()
        before = self.snapshot()
        updates = [
            candidate(title="Completely different", description="updated"),
            candidate(school="合成大学 (Synthetic University)", external_id="",
                      url="https://campus.example/new"),
            candidate(url="https://campus.example/new", title="Reworded"),
            candidate(url="https://campus.example/new", title="Accessible interfaces in classrooms.",
                      external_id=""),
        ]
        for update in updates:
            with self.subTest(update=update):
                with self.assertRaises(ValueError):
                    self.apply([second, update], [0, 1])
                self.assertEqual(self.snapshot(), before)
        report = self.apply([first, second], [1])
        self.assertEqual((report["new"], report["updated"], report["total"]), (1, 0, 1))
        jobs = list(self.db.execute("SELECT * FROM jobs ORDER BY id"))
        self.assertEqual(len(jobs), 2)
        self.assertEqual((jobs[0]["state"], jobs[0]["note"]), ("archived", "人工备注"))
        self.assertEqual(jobs[1]["state"], "pending")
        self.assertEqual(json.loads(jobs[1]["data"])["score"], 0)
        self.assertFalse(list(self.db.execute("SELECT * FROM events")))

    def test_invalid_choice_is_atomic(self):
        before = self.snapshot()
        for choice in [None, 0, [], [True], [-1], [1], ["0"], [0, 0]]:
            with self.subTest(choice=choice):
                with self.assertRaises(ValueError):
                    self.apply([candidate()], choice)
                self.assertEqual(self.snapshot(), before)

    def seed_jobs(self, *jobs):
        stamp = database.now()
        with self.db:
            self.db.executemany("INSERT INTO jobs(data,created_at,updated_at) VALUES (?,?,?)",
                                ((database.dump(job), stamp, stamp) for job in jobs))

    def test_aliases_and_complete_codes_in_legacy_titles_outrank_status(self):
        samples = [
            ("The Example University", "Example University", "X3-RST-Abc｜A / B", "X3-RST-Abc"),
            ("Synthetic University／TU Other", "The Synthetic University",
             "EXAMPLE DC2｜示例项目（DEMO1234）", "DEMO1234"),
            ("测试大学（TU Example）", "TU Example", "导师｜主题（4321）", "4321"),
            ("The Third School / Example Institute", "Example Institute (EI)",
             "Name（联系人）｜A topic（885522）", "885522"),
        ]
        incoming = []
        for i, (school, alias, title, number) in enumerate(samples):
            base = f"https://jobs.example/listings/{i}"
            self.seed_jobs({"school": school, "title": title, "url": base + "/"})
            incoming.append(candidate(school=alias, url=base + "#page=1", title=f"Rewritten topic {i}",
                                      external_id=number.lower(), status="uncertain" if i % 2 else "closed",
                                      deadline="2025-01-01" if i == 0 else "unknown"))
        before = self.snapshot()
        result = preview(self.db, incoming, BATCH, TODAY)
        self.assertEqual(result["counts"], dict(new=0, expired=0, duplicate=4, review=0))
        self.assertTrue(all(item["recheck"] is False for item in result["items"]))
        self.assertEqual(self.snapshot(), before)

    def test_shared_url_finds_later_strong_match_and_rejects_partial_codes(self):
        url = "https://school.example/prospectus.pdf"
        self.seed_jobs(
            {"school": "College", "title": "PhD alpha (7774321)", "url": url},
            {"school": "College", "title": "PhD beta (Ref: QN-4321)", "url": url},
            {"school": "College", "title": "PhD gamma (FL-123)", "url": url},
            {"school": "College", "title": "PhD delta (2027 intake)", "url": url},
        )
        incoming = [candidate(school="College", url=url + "#page=1", title="Reworded", external_id=code)
                    for code in ("4321", "2027", "FL-12", "FL-123", "Job ID: QN-4321")]
        result = preview(self.db, incoming, BATCH, TODAY)
        self.assertEqual([row["status"] for row in result["items"]],
                         ["review", "review", "review", "duplicate", "duplicate"])
        self.assertTrue(all(not item["recheck"] for item in result["items"]))
        self.assertIn("#3", result["items"][3]["message"])
        self.assertIn("#2", result["items"][4]["message"])

    def test_source_conflict_rechecks_only_if_not_explicitly_expired_or_known(self):
        evidence = "页面状态标签显示已过期，校方招聘页与转载平台同岗页均仍显示受理"
        conflict = candidate(evidence=evidence)
        for item, status, recheck in [
            (conflict, "review", True),
            (candidate(status="uncertain", evidence=evidence), "review", True),
            (candidate(evidence="Advert marked expired but campus applications are still open"), "review", True),
            (candidate(evidence="两来源截止日期不一致"), "review", True),
            (candidate(evidence=evidence, deadline="2026-12-12"), "expired", False),
            (candidate(evidence=evidence, status="closed"), "expired", False),
            (candidate(evidence="该招聘页面已过期，停止接受申请。"), "expired", False),
        ]:
            with self.subTest(item=item):
                row, = preview(self.db, [item], BATCH, TODAY)["items"]
                self.assertEqual((row["status"], row["recheck"]), (status, recheck))
        self.seed_jobs({"school": "The Synthetic University", "title": "以前的岗位 (DEMO-1)",
                        "url": conflict["url"] + "/"})
        row, = preview(self.db, [conflict], BATCH, TODAY)["items"]
        self.assertEqual((row["status"], row["recheck"]), ("duplicate", False))

    def test_only_potentially_resolvable_web_evidence_is_rechecked(self):
        for changes, recheck in [
            ({"evidence": ""}, True), ({"evidence": "未核实"}, True), ({"status": "uncertain"}, True),
            ({"deadline": "unknown"}, True), ({"deadline": "rolling"}, True),
            ({"checked_at": "2026-12-13"}, True),
            ({"status": "lead"}, False), ({"evidence": "仅供套磁"}, False),
            ({"deadline": "2027-02-29"}, False), ({"checked_at": "bad"}, False),
            ({"score": 100}, False), ({"status": "not-a-status"}, False),
        ]:
            with self.subTest(changes=changes):
                row, = preview(self.db, [candidate(**changes)], BATCH, TODAY)["items"]
                self.assertEqual(row["status"], "review")
                self.assertIs(row["recheck"], recheck)
                self.assertNotIn("请检查", row["message"])
