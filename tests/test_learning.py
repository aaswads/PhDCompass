"""Chronological replay with a fresh in-memory log, never the user's database."""

import json
import sqlite3
import unittest

from app import database
from app.services import actions, learning, preference, ranking


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        for migration in database.MIGRATIONS:
            self.db.executescript(migration)
        actions.seed(self.db)
        self.config = json.loads(database.dump(database.DEFAULTS))
        for batch in (1, 2):
            self.db.execute("INSERT INTO batches VALUES(?,?,?,'{}')", (batch, "sample.xlsx", database.now()))
        self.tags = {r["name"]: r["id"] for r in self.db.execute("SELECT * FROM tags")}

    def job(self, idx, tags, ai):
        self.db.execute("""INSERT INTO jobs(id,data,batch_id,created_at,updated_at)
                           VALUES (?,?,1,?,?)""", (idx, database.dump({"title": f"Test {idx}", "score": ai}),
                                                  database.now(), database.now()))
        for name in tags:
            self.db.execute("INSERT INTO job_tags VALUES (?,?,'manual')", (idx, self.tags[name]))

    def act(self, kind, ids, **more):
        actions.act(self.db, dict(kind=kind, ids=ids, **more))

    def validate(self):
        # Recompute the fit from the log. The ranker's current data must not influence it.
        jobs = ranking.jobs_for(self.db, self.config)
        return learning.analyze(self.db, jobs, [], self.config["weights"], self.config["explicit"])["validation"]

    def ranked(self):
        jobs = ranking.jobs_for(self.db, self.config)
        p = preference.analyze(self.db, self.config, jobs)
        return learning.analyze(self.db, jobs, p["rows"], p["weights"], p["explicit"])["ranking"]

    def stream(self, n=40, *, early=None, practical=None, missing=None, single_train=False, single_test=False):
        for i in range(1, n + 1):
            positive = i % 2 == 0
            self.job(i, ["HCI" if positive else "Robotics"], None if i in (missing or ()) else 5)
        for i in early or ():
            self.act("expose", [i])
            self.act("skip", [i])
        for i in range(1, n + 1):
            positive = i % 2 == 0 or (single_train if i <= n*7//10 else single_test)
            reasons = ["资助条件不满足"] if i in (practical or ()) else ["研究方向不感兴趣"]
            self.act("keep" if positive else "reject", [i], reasons=reasons)

    def test_pending_only_exact_matches_and_missing_evidence(self):
        self.config["explicit"].update(interests=" hci，Education ", avoid="ROBOTICS")
        for i, tags in enumerate([["HCI"], ["Robotics"], ["HCI", "Robotics"], ["Healthcare"], []], 1):
            self.job(i, tags, i)
        self.act("keep", [4])
        ranks = self.ranked()
        self.assertEqual(list(ranks), ["1", "2", "3", "5"])
        self.assertEqual([r["explicit"] for r in ranks.values()], [1, -1, 0, 0])
        self.assertEqual(ranks["3"]["matched"], ["HCI"])
        self.assertEqual(ranks["3"]["avoided"], ["Robotics"])
        self.assertTrue(all(r["score"] is None and not r["factors"] for r in ranks.values()))

    def test_shrinkage_threshold_and_dimension_balancing_ignore_ai(self):
        for i in range(1, 11):
            self.job(i, ["HCI"] + (["Education"] if i <= 5 else []), 2)
        self.job(11, ["HCI"], 0)
        self.job(12, ["Education"], 10)
        self.job(13, ["Education", "HCI"], None)
        self.act("keep", [1, 2, 3, 4])
        self.assertIsNone(self.ranked()["11"]["score"])
        self.act("keep", list(range(5, 11)))
        ranks = self.ranked()
        self.assertEqual(ranks["11"]["score"], 0.5)
        self.assertAlmostEqual(ranks["12"]["score"], 1/3, places=6)
        self.assertAlmostEqual(ranks["13"]["score"], (0.5 + 1/3) / 2, places=6)
        self.assertAlmostEqual(sum(f["contribution"] for f in ranks["13"]["factors"]), ranks["13"]["score"])
        self.db.execute("UPDATE jobs SET data=json_set(data,'$.score',9)")
        self.assertEqual(self.ranked(), ranks)
        self.config["weights"]["keep"] = 2
        self.assertEqual(self.ranked()["11"]["score"], 1)

    def test_uses_original_cross_tag_bonus_but_not_unexplained_double_reject(self):
        for i in range(1, 8):
            self.job(i, ["Robotics" if i == 6 else "HCI"], 7)
        self.act("keep", list(range(1, 7)))
        for i in range(1, 6):
            self.act("compare", [i, 6], result="left")
        rank = self.ranked()["7"]
        self.assertAlmostEqual(rank["score"], round(1 + 10/9, 3) / 3, places=6)
        self.act("compare", [1, 2], result="neither")
        self.assertEqual(self.ranked()["7"], rank)

    def test_chronological_first_decisions_and_half_credit_for_ties(self):
        self.stream()
        v = self.validate()
        self.assertTrue(v["ready"])
        self.assertEqual((v["train"], v["test"], v["paired"]), (28, 12, 12))
        self.assertEqual((v["positive"], v["negative"]), (6, 6))
        self.assertEqual((v["personal_auc"], v["ai_auc"], v["delta"]), (1, 0.5, 0.5))
        self.assertEqual(v["proxy_ai"], 0)
        # Neither the live profile, later AI updates, nor subsequent edits can affect replay.
        self.config["explicit"].update(interests="Robotics", avoid="HCI")
        self.act("tags", list(range(1, 41)), mode="replace", tag_ids=[self.tags["Robotics"]])
        self.act("favorite", [30, 32])
        self.act("compare", [30, 32], result="neither", reasons=["研究方向不感兴趣"])
        self.db.execute("UPDATE jobs SET data=json_set(data,'$.score',id%2),batch_id=2")
        self.assertEqual(self.validate(), v)

    def test_unseen_holdout_excludes_skips_and_practical_rejections(self):
        self.stream(60, early=[44, 48], practical=[43])
        v = self.validate()
        self.assertEqual((v["train"], v["test"], v["paired"]), (42, 16, 15))
        self.assertEqual((v["excluded_seen"], v["excluded_practical"]), (2, 1))
        self.assertTrue(v["ready"])
        self.job(61, ["Education"], 5)
        self.act("favorite", [61])
        self.act("undo", [])
        self.assertEqual(self.validate(), v)

    def test_legacy_scores_require_unchanged_batch_and_missing_tags_stay_unknown(self):
        self.stream(60, missing=[44])
        # A known empty score must never fall back to the current source score.
        self.db.execute("UPDATE jobs SET data=json_set(data,'$.score',9) WHERE id=44")
        self.db.execute("UPDATE events SET after=json_remove(after,'$.ai_score') WHERE job_id!=44")
        self.db.execute("UPDATE jobs SET batch_id=2 WHERE id=45")
        self.db.execute("UPDATE events SET tags='[]' WHERE job_id=46")
        v = self.validate()
        self.assertEqual((v["missing_ai"], v["unscored"], v["proxy_ai"]), (2, 1, 15))
        self.assertEqual(v["paired"], 15)
        self.assertTrue(v["ready"])

    def test_bulk_operation_never_straddles_the_cutoff(self):
        for i in range(1, 41):
            self.job(i, ["HCI"], 8)
        self.act("keep", list(range(1, 27)))
        self.act("reject", list(range(27, 32)))
        self.act("keep", list(range(32, 41)))
        v = self.validate()
        self.assertEqual((v["train"], v["test"]), (31, 9))
        self.assertFalse(v["ready"])
        cuts = [(b["train"], b["test"]) for b in v["rolling"]["blocks"]]
        self.assertEqual(cuts, [(26, 0), (26, 14), (40, 0)])

    def test_expanding_windows_pool_only_within_period_comparisons(self):
        # Block sizes: 6x6, 3x9 and 6x6. AI ranks well, poorly, then ties.
        self.stream(60)
        for i in (38, 40, 42):
            self.db.execute("UPDATE events SET kind='reject' WHERE job_id=?", (i,))
        self.db.execute("""UPDATE events SET after=json_set(after, '$.ai_score',
                           CASE WHEN job_id <= 36 THEN (kind='keep')*10
                                WHEN job_id <= 48 THEN (kind='reject')*10 ELSE 5 END)""")
        result = self.validate()["rolling"]
        self.assertTrue(result["ready"])
        self.assertEqual(result["method"], "40/20/20/20")
        self.assertEqual(result["usable_blocks"], 3)
        self.assertEqual([b["train"] for b in result["blocks"]], [24, 36, 48])
        self.assertEqual([b["pairs"] for b in result["blocks"]], [36, 27, 36])
        self.assertEqual([b["ai_auc"] for b in result["blocks"]], [1, 0, .5])
        self.assertEqual((result["positive"], result["negative"], result["paired"]), (15, 21, 36))
        self.assertEqual(result["pairs"], 99)
        self.assertEqual(result["ai_auc"], round((36 + 18) / 99, 6))
        # The second block contains three negatives tied with the three positives.
        self.assertEqual(result["personal_auc"], round((36 + 18 + 4.5 + 36) / 99, 6))
        self.assertEqual(result["delta"], round((94.5 - 54) / 99, 6))

    def test_one_usable_window_does_not_publish_aggregate_auc(self):
        self.stream(60, early=[26, 28], practical=[25], missing=[37, 38, 39])
        rolling = self.validate()["rolling"]
        a, b, c = rolling["blocks"]
        self.assertEqual((a["excluded_seen"], a["excluded_practical"], a["paired"]), (2, 1, 9))
        self.assertEqual((b["paired"], b["missing_ai"]), (9, 3))
        self.assertTrue(c["ready"])
        self.assertEqual(rolling["usable_blocks"], 1)
        self.assertEqual((rolling["paired"], rolling["pairs"]), (12, 36))
        self.assertFalse(rolling["ready"])
        self.assertTrue(all(rolling[k] is None for k in ("personal_auc", "ai_auc", "delta")))

    def test_unusable_last_block_does_not_change_earlier_scores(self):
        self.stream(60)
        before = self.validate()["rolling"]
        # Only the last test block loses coverage. Training and earlier tests stay fixed.
        self.db.execute("UPDATE events SET tags='[]' WHERE job_id>48")
        after = self.validate()["rolling"]
        self.assertTrue(after["ready"])
        self.assertEqual(before["blocks"][:2], after["blocks"][:2])
        self.assertEqual(after["blocks"][2]["unscored"], 12)
        self.assertEqual((after["paired"], after["pairs"], after["usable_blocks"]), (24, 72, 2))
        self.assertEqual((after["personal_auc"], after["ai_auc"]), (1, .5))

    def test_insufficient_training_withheld_class_and_missing_ai_hide_auc(self):
        for options in ({"n": 12}, {"single_train": True}, {"single_test": True}, {"missing": range(29, 36)}):
            with self.subTest(options=options):
                self.db.execute("SAVEPOINT trial")
                self.stream(**options)
                v = self.validate()
                self.assertFalse(v["ready"])
                self.assertTrue(v["message"])
                self.assertTrue(all(v[k] is None for k in ("personal_auc", "ai_auc", "delta")))
                self.db.execute("ROLLBACK TO trial")
                self.db.execute("RELEASE trial")
