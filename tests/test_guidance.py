"""Application guidance uses an isolated database and never runs a network job."""
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database as store
from app.main import app
from app.services import guidance


def job(**values):
    return dict(dict(id=1, state='shortlist', application='未申请', favorite=0, effective_track='open',
                     comparison={'opponents': 0}, days=None, review_days=None), **values)


def describe(j, **kw):
    model = dict(score=None, factors=[], explicit=0)
    return guidance.describe(j, model, kw.get('row', {}), '2026-02-10', kw.get('blind', False))


class GuidanceRules(unittest.TestCase):
    def test_scope_and_gate(self):
        for row in (job(state='pending'), job(state='archived'), job(application='放弃申请'),
                    job(duplicate_of=2), job(application='已录取'), job(application='已收到拒信')):
            self.assertFalse(guidance.in_scope(row))
        for row in (job(days=-1), job(eligible=0), job(effective_track='paused'),
                    job(recheck={'status':'closed'})):
            g = describe(row, row={'pinned':1,'started':1})
            self.assertEqual(g['group'], '暂缓')
            self.assertFalse(g['active'] or g['started'])
            self.assertIsNone(g['score'])
        self.assertEqual(describe(job(application='等待回复', days=-3))['group'], '已投跟进')
        self.assertEqual(describe(job(effective_track='lead'))['group'], '联系导师')
        self.assertEqual(describe(job(eligible=1, days=40, due_kind='申请', due='2026-03-22'))['group'], '优先准备')

    def test_missing_values_and_blind_mode(self):
        j = job(score=9, review_days=0, review_md='02-10')
        g = describe(j)
        self.assertEqual((g['group'],g['coverage'],g['score']), ('核对条件',25,90))
        self.assertIn('年度',g['step'])
        self.assertIsNone(describe(j, blind=True)['score'])
        self.assertEqual(describe(job(interest=0, favorite=1))['score'],0)
        self.assertIsNone(describe(job(funding='全奖待确认'))['score'])
        self.assertEqual(describe(job(recheck={'funding_type':'salary'}))['coverage'],15)
        self.assertEqual(describe(job(),row={'ready':0})['score'],0)

    def test_opponent_diversity_and_manual_override(self):
        one = job(interest_estimate=90, comparison={'opponents':1})
        many = job(interest_estimate=90, comparison={'opponents':5})
        self.assertLess(describe(one)['score'], describe(many)['score'])
        self.assertEqual(describe({**one, 'interest':3})['score'], 30)
        self.assertNotIn('interest', one)

    def test_urgent_dates_are_not_overruled_by_high_match_or_undated_leads(self):
        rows = [job(id=1,score=10),job(id=2,review_days=0,review_md='02-10',favorite=1),
                job(id=3,days=0,due='2026-02-10',due_kind='申请',score=1),
                job(id=4,effective_track='lead',favorite=1),job(id=5,eligible=0,favorite=1)]
        for j in rows:
            j['guide'] = describe(j)
        self.assertEqual([j['id'] for j in sorted(rows,key=guidance.order)], [3,2,1,4,5])
        self.assertEqual(rows[2]['guide']['group'],'立即处理')
        rows[0]['guide']['pinned'] = 1
        self.assertEqual(min(rows,key=guidance.order)['id'],1)


class TodayFlow(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(store,'DB_PATH',root/'data'/'trial.sqlite3'))
        self.client = self.enterContext(TestClient(app,base_url='http://127.0.0.1',headers={'X-Compass':'local'}))
        with store.session(True) as db:
            for i in range(1,4):
                db.execute("""INSERT INTO jobs(id,data,state,created_at,updated_at)
                            VALUES(?,?,?,?,?)""",(i,store.dump({'school':'Example','score':10-i,'title':str(i)}),
                                                  'shortlist' if i<3 else 'archived',store.now(),store.now()))

    def send(self, action, i=1, **kw):
        r = self.client.post('/api/today',json=dict(id=i,action=action,**kw))
        self.assertEqual(r.status_code,200,r.text)
        return self.guides(r.json())

    def guides(self, data=None):
        data = data or self.client.get('/api/state').json()
        return {j['id']:j['guide'] for j in data['jobs'] if 'guide' in j}

    def test_persistence_resume_and_no_side_effects(self):
        self.assertEqual(self.send('pin',2)[2]['rank'],1)
        self.assertEqual(self.send('start')[1]['rank'],1)
        self.assertTrue(self.guides()[1]['started'])
        self.assertEqual(self.send('ready')[1]['ready'],1)
        self.assertIsNone(self.send('clear')[1]['ready'])
        self.assertFalse(self.send('start',2)[1]['started'])
        self.assertTrue(self.send('done',2)[2]['done'])
        self.assertFalse(self.guides()[2]['active'])
        self.assertTrue(self.send('restore',2)[2]['active'])
        self.assertEqual(self.send('unpin',2)[1]['rank'],1)
        with store.session() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
            self.assertFalse(db.execute("SELECT 1 FROM jobs WHERE interest IS NOT NULL OR plan!='' OR application!='未申请'").fetchone())

    def test_restore_at_midnight_and_on_chosen_date(self):
        day = guidance.today()
        self.send('done')
        self.send('defer',2,resume_on=(day+timedelta(days=2)).isoformat())
        with patch.object(guidance,'today',return_value=day+timedelta(days=1)):
            self.assertTrue(self.guides()[1]['active'])
            self.assertFalse(self.guides()[2]['active'])
        with patch.object(guidance,'today',return_value=day+timedelta(days=2)):
            self.assertTrue(self.guides()[2]['active'])

    def test_submission_finishes_started_item_without_losing_application(self):
        self.send('pin')
        self.send('start')
        r = self.client.post('/api/actions',json=dict(kind='edit',ids=[1],fields={'application':'已申请'}))
        self.assertEqual(r.status_code,200,r.text)
        g = self.guides()
        self.assertEqual((g[1]['group'],g[1]['done'],g[1]['pinned']),('已投跟进',True,0))
        self.assertEqual(g[2]['rank'],1)

    def test_bad_action_and_past_dates_are_rejected(self):
        for payload in [dict(id=3,action='start'),dict(id=1,action='submit'),dict(id=1,action='defer'),
                        dict(id=1,action='defer',resume_on=guidance.today().isoformat())]:
            self.assertIn(self.client.post('/api/today',json=payload).status_code,(400,422))
        self.assertTrue(self.guides()[1]['active'])

    def test_version_four_migration_and_restore(self):
        with store.session(True) as db:
            for table in ('daily_actions','duplicate_decisions','recheck_items','recheck_runs'):
                db.execute('DROP TABLE '+table)
            db.execute('PRAGMA user_version=4')
        name=self.client.post('/api/backup').json()['name']
        store.init_db()
        self.send('done')
        res=self.client.post('/api/restore',json=dict(name=name,confirm=True))
        self.assertEqual(res.status_code,200,res.text)
        self.assertTrue(self.guides()[1]['active'])
        self.assertEqual(len(self.guides()),2)
