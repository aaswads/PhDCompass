"""Build synthetic workbooks in memory and import into temporary databases."""
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from app import database
from app.services.excel_import import run


def xlsx(*rows, sheet="测试岗位"):
    book = Workbook()
    book.active.title = sheet
    for row in rows:
        book.active.append(row)
    stream = io.BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mock = patch.object(database, "DB_PATH", Path(tmp.name) / "test.sqlite3")
        mock.start()
        self.addCleanup(mock.stop)
        database.init_db()

    def submit(self, content, commit=True, **kwargs):
        with database.session(write=commit) as db:
            return run(db, content, "测试.xlsx", commit=commit, **kwargs)

    def rows(self, sql):
        with database.session() as db:
            return list(db.execute(sql))

    def test_multisheet_import_is_repeatable_and_ignores_index(self):
        book = Workbook()
        book.active.title = "按校查看"
        book.active.append(["学校", "岗位名称"])
        book.active.append(["示例学院", "索引条目"])
        header = ["学校", "岗位名称", "状态", "匹配度", "截止日期", "岗位链接", "导师主页 2"]
        primary = book.create_sheet("chance")
        primary.append(header)
        primary.append(["示例学院 QS 2030: =25", "课题甲", "", 8.5, "2030-05-01", "查看岗位", "实验室"])
        primary["F2"].hyperlink = "https://example.test/jobs/a"
        primary["G2"].hyperlink = "https://example.test/lab"
        for sheet, rows in [
            ("低优先级", [["示例学院", "课题乙"]]),
            ("已归档", [["示例学院", "课题丙", "已收到拒信"], ["示例学院", "课题丁", "已归档"]]),
            ("已申请", [["示例学院", "课题戊"]]),
        ]:
            ws = book.create_sheet(sheet)
            ws.append(header)
            for row in rows:
                ws.append(row)
        stream = io.BytesIO()
        book.save(stream)
        book.close()
        source = stream.getvalue()
        first = self.submit(source)
        self.assertEqual(first["sha256"], hashlib.sha256(source).hexdigest())
        self.assertEqual(first["sheets"], {"chance": 1, "低优先级": 1, "已归档": 2, "已申请": 1})
        self.assertEqual(first["ignored"], ["按校查看"])
        self.assertEqual((first["new"], first["skipped"]), (5, 0))
        self.assertEqual(first["warnings"], [])
        sample = first["samples"][0]
        self.assertEqual((sample["qs"], sample["score"], sample["deadline"]), ("=25", 8.5, "2030-05-01"))
        self.assertEqual(sample["raw"]["岗位链接"], "查看岗位")
        self.assertEqual(sample["url"], "https://example.test/jobs/a")
        self.assertEqual(sample["links"]["导师主页 2"], "https://example.test/lab")
        second = self.submit(source)
        self.assertEqual((second["new"], second["updated"], second["duplicate"]), (0, 0, 5))
        self.assertEqual(len(self.rows("SELECT * FROM batches")), 2)
        jobs = self.rows("SELECT data, state, application FROM jobs")
        self.assertEqual(len(jobs), 5)
        self.assertEqual(sum(json.loads(row["data"])["score"] is None for row in jobs), 4)
        self.assertEqual({json.loads(row["data"])["title"]: (row["state"], row["application"]) for row in jobs}, {
            "课题甲": ("pending", "未申请"),
            "课题乙": ("pending", "未申请"),
            "课题丙": ("archived", "已收到拒信"),
            "课题丁": ("archived", "待核实"),
            "课题戊": ("shortlist", "已申请"),
        })
        self.assertFalse(self.rows("SELECT * FROM events"))

    def test_mapping_preview_then_commit_with_unknown_columns(self):
        file = xlsx(["单位A", "主题B", "日程C", "分数D", "额外内容"],
                    ["学校", "标题\n正文", "12月16日", 0, "留存"],
                    ["另一个院校", "题目", "2027年2月1日优先\n2027-03-01最终", "93%", None],
                    ["未知院校", "另一题目", "滚动", 35, "主题"])
        preview = self.submit(file, commit=False)
        self.assertEqual(preview["new"], 0)
        self.assertIn("单位A", preview["headers"])
        fields = dict(school="单位A", description="主题B", deadline="日程C", score="分数D")
        preview = self.submit(file, mapping=fields, commit=False)
        self.assertEqual(preview["new"], 3)
        self.assertFalse(self.rows("SELECT * FROM jobs"))
        self.assertFalse(self.rows("SELECT * FROM batches"))
        report = self.submit(file, mapping=preview["mapping"])
        first, second, third = report["samples"]
        self.assertIsNone(first["deadline"])
        self.assertEqual(first["raw"]["额外内容"], "留存")
        self.assertEqual((first["title"], first["description"], first["score"]), ("标题", "正文", 0))
        self.assertEqual(second["deadlines"], ["2027-02-01", "2027-03-01"])
        self.assertEqual(second["score"], 9.3)
        self.assertIsNone(third["score"])
        self.assertTrue(report["warnings"])

    def test_update_does_not_erase_application_or_review(self):
        self.submit(xlsx(["岗位编号", "学校", "岗位名称", "岗位链接", "备注", "研究匹配/10"],
                         ["A-1", "学校甲", "原课题", "https://example.test/x", "原备注", 9]))
        with database.session(write=True) as db:
            db.execute("""UPDATE jobs SET state='shortlist', favorite=1, touched=1, note='人工意见',
                          interest=8.5, application='等待回复', track='paused', milestones=? WHERE id=1""",
                       (database.dump([{"kind":"推荐信", "date":"01-10", "note":"催交"}]),))
            db.execute("INSERT INTO job_tags(job_id,tag_id,origin) VALUES(1,1,'manual'),(1,2,'blocked')")
            db.execute("""INSERT INTO events(job_id,kind,created_at,batch_id) VALUES(1,'favorite',?,1)""",
                       (database.now(),))
        update = xlsx(["学校", "岗位编号", "岗位名称", "岗位链接", "备注"],
                      ["学校甲", "A-1", "更新名称", "https://example.test/y", "更新来源"], sheet="已归档")
        report = self.submit(update)
        self.assertEqual(report["updated"], 1)
        job, = self.rows("SELECT * FROM jobs")
        self.assertEqual(job["state"], "shortlist")
        self.assertEqual((job["favorite"], job["note"], job["interest"]), (1, "人工意见", 8.5))
        self.assertEqual(job["application"], "等待回复")
        self.assertEqual(job["track"], "paused")
        self.assertEqual(json.loads(job["milestones"])[0]["note"], "催交")
        data = json.loads(job["data"])
        self.assertEqual((data["score"], data["title"], data["source_note"]), (9, "更新名称", "更新来源"))
        self.assertEqual([r[0] for r in self.rows("SELECT origin FROM job_tags ORDER BY tag_id")],
                         ["manual", "blocked"])
        self.assertEqual(self.rows("SELECT batch_id FROM events")[0][0], 1)
        self.assertEqual(self.submit(update)["duplicate"], 1)

    def test_shared_url_manual_merge_and_transaction_rollback(self):
        header = ["学校", "岗位名称", "岗位链接"]
        url = "https://example.test/department"
        file = xlsx(header, ["学校甲", "课题一", url], ["学校甲", "课题二", url])
        self.assertEqual(self.submit(file)["new"], 2)
        self.assertEqual(self.submit(file)["duplicate"], 2)
        update = xlsx(header, ["学校乙", "新课题", "https://example.test/other"],
                      ["学校甲", "新名称", url + "/?utm_source=campaign"])
        conflict, = self.submit(update, commit=False)["conflicts"]
        self.assertEqual(len(conflict["candidates"]), 2)
        key = conflict["key"]
        with self.assertRaisesRegex(ValueError, "疑似重复"):
            self.submit(update, choices={key: "9999"})
        self.assertEqual(len(self.rows("SELECT * FROM batches")), 2)
        self.assertEqual(len(self.rows("SELECT * FROM jobs")), 2)
        for choice, field in [("new", "new"), ("skip", "skipped")]:
            report = self.submit(update, commit=False, choices={key: choice})
            self.assertEqual(report[field], 2 if field == "new" else 1)
        report = self.submit(update, choices={key: "2"})
        self.assertEqual((report["updated"], report["new"]), (1, 1))
        self.assertEqual(self.submit(update)["duplicate"], 2)
        with patch("app.services.actions.auto_tag", side_effect=RuntimeError("测试回滚")):
            with self.assertRaises(RuntimeError):
                self.submit(xlsx(header, ["学校丙", "未完成", None]))
        self.assertEqual(len(self.rows("SELECT * FROM jobs")), 3)
        self.assertEqual(len(self.rows("SELECT * FROM batches")), 4)

    def test_fallback_dedupe_and_fuzzy_title_confirmation(self):
        header = ["学校", "岗位名称", "资助"]
        self.assertEqual(self.submit(xlsx(header, ["A", "Test 12345", "a"],
                                          ["A", "Test 12345", "a"]))["duplicate"], 1)
        self.assertEqual(self.submit(xlsx(header, ["A", "test  12345", "b"]))["updated"], 1)
        report = self.submit(xlsx(header, ["A", "Test 12346", "b"]), commit=False)
        self.assertEqual(len(report["conflicts"]), 1)

    def test_recycled_job_number_and_numeric_percent_format(self):
        wb = Workbook()
        ws = wb.active
        ws.append(["学校", "岗位名称", "岗位编号", "匹配度"])
        ws.append(["A", "First", "01", 0.95])
        ws.append(["A", "Second", "01", 0.865])
        ws["D2"].number_format = "0.0%"
        stream = io.BytesIO()
        wb.save(stream)
        wb.close()
        file = stream.getvalue()
        report = self.submit(file, commit=False)
        self.assertEqual([s["score"] for s in report["samples"]], [9.5, 0.865])
        conflict, = report["conflicts"]
        self.assertEqual(conflict["sibling"]["title"], "First")
        self.assertEqual(self.submit(file, choices={conflict["key"]: "new"})["new"], 2)
        self.assertEqual(self.submit(file)["duplicate"], 2)

    def test_unsupported_files_and_link_schemes(self):
        with self.assertRaisesRegex(ValueError, "XLSX"):
            self.submit(b"not an xlsx")
        header = ["学校", "岗位名称", "官方链接"]
        rows = [["A", "测试一", "javascript:alert(1)"], ["B", "测试二", "file:///C:/example"],
                ["C", "测试三", '=HYPERLINK("https://example.test/a","查看")']]
        result = self.submit(xlsx(header, *rows))
        self.assertEqual([s["url"] for s in result["samples"]], ["", "", "https://example.test/a"])
        self.assertEqual(result["samples"][0]["raw"]["官方链接"], "javascript:alert(1)")
