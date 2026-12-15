"""Offline CLI, evidence and API checks against isolated workbench databases."""
import io
import json
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database as store
from app.main import app
from app.services import recheck
from app.services import recheck_evidence as evidence

NOW = datetime.now(evidence.BEIJING)
TODAY = NOW.date()
DUE = (TODAY + timedelta(days=25)).isoformat()
URL = 'https://example.test/vacancies/TEST-42'
ORIGINAL = dict(school='Example University', title='PhD Researcher', external_id='TEST-42', url=URL)


def answer(**changes):
    result = dict(**ORIGINAL, checked_at=TODAY.isoformat(), deadline=DUE, status='open',
                  evidence=f'校方正在接受申请，截止 {DUE} 14:00 UTC。',
                  time='14:00', timezone='UTC', language='英语', materials='CV、成绩单',
                  funding='博士带薪合同 4 年', advisor='待确认',
                  assessment=dict(kind='direct_vacancy', source='official', authority_url=URL,
                                  funding_type='salary', department='工学院', route='校方网申系统提交材料',
                                  hard_check='pass'))
    return {**result, **changes}


def observed(item, urls=(URL,), job=ORIGINAL):
    opened = {evidence.gate._url_key(u) for u in urls}
    return evidence._observation(job, item, opened, NOW)[0]


class RecheckEvidenceTests(unittest.TestCase):
    def test_only_actual_vacancy_and_authority_visits_count(self):
        item = answer()
        self.assertIsNone(observed(item, []))
        authority = 'https://school.test/recruitment/test-42'
        item['assessment'].update(source='designated', authority_url=authority)
        self.assertIsNone(observed(item))
        self.assertIsNone(observed(item, [authority]))
        result = observed(item, [URL, authority])
        self.assertEqual(result['status'], 'open')
        self.assertEqual(result['advisor'], '')
        self.assertEqual(result['funding_type'], 'salary')
        self.assertEqual(result['timezone'], 'UTC')
        self.assertEqual(result['authority_url'], authority)

    def test_closed_requires_current_consistent_evidence_for_the_same_vacancy(self):
        old = (TODAY - timedelta(days=1)).isoformat()
        item = answer(status='closed', deadline=old, evidence=f'申请已截止，截止日期为 {old}。')
        self.assertEqual(observed(item)['status'], 'closed')
        self.assertIsNone(observed(item, []))
        for changes in [dict(title='Another project'), dict(external_id='OTHER'),
                        dict(checked_at=old), dict(school='Other university'),
                        dict(evidence='详情页 404，可能已关闭'), dict(evidence='已关闭但仍在接受申请'),
                        dict(deadline=DUE, evidence=f'申请已截止，截止日期为 {DUE}。')]:
            with self.subTest(changes=changes):
                self.assertIsNone(observed({**item, **changes}))

    def test_cross_midnight_compares_the_instant_instead_of_the_calendar_date(self):
        now = NOW.replace(hour=1, minute=0)
        yesterday = (TODAY - timedelta(days=1)).isoformat()
        item = answer(deadline=yesterday, time='22:00', timezone='UTC-05:00',
                      evidence=f'校方正在接受申请，截止 {yesterday} 22:00 UTC-05:00。')
        opened = {evidence.gate._url_key(URL)}
        result = evidence._observation(ORIGINAL, item, opened, now)[0]
        self.assertEqual(result['status'], 'open')
        result = evidence._observation(ORIGINAL, item, opened, now.replace(hour=13))[0]
        self.assertEqual(result['status'], 'uncertain')

    def test_no_inferred_date_time_route_or_funding(self):
        item = answer(deadline='12-31', funding='待复核')
        result = observed(item)
        self.assertEqual((result['deadline'], result['time'], result['timezone']), ('', '', ''))
        self.assertEqual(result['status'], 'uncertain')
        self.assertEqual(result['funding_type'], 'unknown')
        self.assertEqual(observed(answer(timezone='CST'))['timezone'], '')
        self.assertEqual(observed(answer(timezone='Europe/Paris'))['timezone'], '')
        self.assertEqual(observed(answer(evidence=f'正在接受申请，{DUE} 或 2099-02-10 截止。'))['deadline'], '')
        self.assertEqual(observed(answer(deadline='rolling'))['deadline'], '')
        rolling = answer(deadline='rolling', evidence='岗位正在接受申请，滚动招收。')
        self.assertEqual(observed(rolling)['status'], 'open')
        rolling['assessment']['route'] = ''
        self.assertEqual(observed(rolling)['status'], 'uncertain')

    def test_stream_distinguishes_search_hit_from_visited_page(self):
        class FakeProcess:
            def wait(self, timeout):
                return 0

        def simulate(ref):
            def execute(prompt, limit, cancel, progress, *, output_schema, parse):
                events = [
                    dict(type='item.completed', item=dict(type='web_search', action=dict(type='other'),
                                                          results=[dict(url=URL, ref_id=ref)])),
                    dict(type='item.completed', item=dict(type='agent_message', phase='final_answer',
                                                          text=json.dumps({'candidates': [answer()]}))),
                    dict(type='turn.completed'),
                ]
                proc = FakeProcess()
                proc.stdout = [json.dumps(event) for event in events]
                return evidence.runner._stream(proc, cancel, progress, limit, io.BytesIO(), parse=parse)

            with patch.object(evidence.runner, '_execute', side_effect=execute):
                return evidence.verify([ORIGINAL], 'rules', threading.Event(), lambda count: None)[0][0]

        self.assertIsNone(simulate('turn1search0'))
        self.assertEqual(simulate('turn1view0')['status'], 'open')


class RecheckApiTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(store, 'DB_PATH', Path(temp) / 'data' / 'test.sqlite3'))
        skills = [dict(name=n, ready=True) for n in ('PhD Radar', 'Euro PhD', 'PhD Compass')]
        self.skills = self.enterContext(patch.object(recheck.search_skills, 'load',
                                                     return_value=(skills, 'FAKE_PRIVATE_RULES')))
        self.enterContext(patch.object(recheck.runner, 'check', return_value=dict(ready=True, message='ok')))
        self.runner = self.enterContext(patch.object(recheck.runner, '_execute', side_effect=self.execute))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1'))
        self.items = [answer()]
        self.prompt = ''
        self.source = dict(ORIGINAL, url=URL + '?utm_source=TRACKING&token=PRIVATE_SECRET#PRIVATE_FRAGMENT',
                           source_note='PRIVATE_SOURCE', deadline_text='2026-03-01', source_status='open',
                           raw={'private': 'PRIVATE_RAW'}, language='原始语言要求')
        with store.session(True) as db:
            for data in (self.source, dict(ORIGINAL, title='UNSELECTED', url=URL+'-other')):
                db.execute("""INSERT INTO jobs(data,created_at,updated_at,state,note,plan,interest)
                              VALUES (?,?,?,'shortlist','PRIVATE_NOTE','PRIVATE_PLAN',7)""",
                           (store.dump(data), store.now(), store.now()))

    def execute(self, prompt, limit, cancel, progress, *, output_schema, parse):
        self.prompt = prompt
        progress(2)
        return parse(json.dumps({'candidates': self.items}), {evidence.gate._url_key(URL)}, 2)

    def post(self, path='start', **changes):
        payload = {**dict(ids=[1], confirm=True), **changes} if path == 'start' else {}
        return self.client.post('/api/recheck/'+path, json=payload, headers={'X-Compass': 'local'})

    def run_check(self):
        posted = self.post()
        self.assertEqual(posted.status_code, 200, posted.text)
        path = '/api/recheck/' + posted.json()['id']
        for _ in range(100):
            run = self.client.get(path).json()
            if run['status'] not in ('queued', 'running') and not recheck._workers:
                return run
            time.sleep(.02)
        self.fail('Offline recheck did not finish')

    def source_rows(self):
        with store.session() as db:
            return [dict(r) for r in db.execute('SELECT * FROM jobs ORDER BY id')]

    def test_explicit_bounded_launch_and_minimal_private_input(self):
        before = self.source_rows()
        self.assertFalse(self.client.get('/api/recheck').json()['runs'])
        self.assertEqual(self.client.post('/api/recheck/start', json={'ids':[1]}).status_code, 403)
        for changes in [dict(ids=[]), dict(ids=[1, 1]), dict(ids=[999]), dict(ids=[1,2,3,4,5,6]),
                        dict(ids=['1']), dict(confirm=False), dict(focus='private')]:
            self.assertIn(self.post(**changes).status_code, (400, 422))
        self.runner.assert_not_called()
        run = self.run_check()
        self.assertEqual(run['status'], 'completed', run)
        self.assertEqual(run['searches'], 2)
        self.assertIn('FAKE_PRIVATE_RULES', self.prompt)
        self.assertIn(URL, self.prompt)
        for token in ['UNSELECTED', 'PRIVATE_NOTE', 'PRIVATE_PLAN', 'PRIVATE_FRAGMENT', 'PRIVATE_SECRET',
                      'PRIVATE_RAW', 'PRIVATE_SOURCE', 'TRACKING', '原始语言要求', '2026-03-01']:
            self.assertNotIn(token, self.prompt)
        self.assertNotIn('FAKE_PRIVATE_RULES', self.client.get('/api/recheck').text)
        self.assertEqual(self.source_rows(), before)
        self.assertEqual(run['items'][0]['changes']['deadline'], '2026-03-01')
        job = self.client.get('/api/jobs/1').json()
        self.assertEqual(job['recheck']['materials'], 'CV、成绩单')
        self.assertIsNone(self.client.get('/api/jobs/2').json()['recheck'])

    def test_invalid_evidence_never_erases_good_history_or_attaches_to_a_changed_job(self):
        self.run_check()
        self.items = [answer(status='closed', evidence='页面不存在')]
        run = self.run_check()
        self.assertIsNone(run['items'][0]['result'])
        self.assertTrue(run['items'][0]['message'])
        self.assertEqual(self.client.get('/api/jobs/1').json()['recheck']['status'], 'open')
        with store.session(True) as db:
            db.execute('UPDATE jobs SET data=? WHERE id=1', (store.dump({**self.source,'title':'Other'}),))
        self.assertIsNone(self.client.get('/api/jobs/1').json()['recheck'])
        self.assertEqual(len(self.client.get('/api/recheck').json()['runs']), 2)

    def test_refresh_after_a_human_edit_keeps_the_edit_and_reports_source_changes(self):
        self.run_check()

        def edit_during_check(*args, **kwargs):
            with store.session(True) as db:
                db.execute("UPDATE jobs SET note='NEW_NOTE',eligible=0 WHERE id=1")
            return self.execute(*args, **kwargs)

        self.runner.side_effect = edit_during_check
        self.items = [answer(status='closed', evidence='官方申请入口已关闭。', deadline='unknown')]
        checked = self.run_check()['items'][0]
        self.assertEqual(checked['changes']['status'], 'open')
        self.assertEqual(checked['result']['status'], 'closed')
        job = self.client.get('/api/jobs/1').json()
        self.assertEqual((job['note'], job['eligible'], job['state']), ('NEW_NOTE', 0, 'shortlist'))

    def test_copy_merged_during_verification_is_never_published_or_rechecked(self):
        def merge_during_check(*args, **kwargs):
            with store.session(True) as db:
                db.execute("""INSERT INTO duplicate_decisions(left_id,right_id,primary_id,created_at)
                              VALUES(1,2,2,?)""", (store.now(),))
            return self.execute(*args, **kwargs)

        self.runner.side_effect = merge_during_check
        checked = self.run_check()['items'][0]
        self.assertIsNone(checked['result'])
        self.assertEqual(self.post().status_code, 400)
        self.runner.assert_called_once()

    def test_cancel_and_restart_do_not_publish_or_replay(self):
        started = threading.Event()

        def hold(prompt, limit, cancel, progress, **options):
            started.set()
            cancel.wait(4)
            return self.execute(prompt, limit, cancel, progress, **options)

        self.runner.side_effect = hold
        run = self.post().json()
        self.assertTrue(started.wait(3))
        self.assertTrue(self.client.get('/api/state').json()['recheckActive'])
        self.assertEqual(self.post().status_code, 400)
        self.assertEqual(self.client.post('/api/pool/start', json={'limit':1},
                                          headers={'X-Compass':'local'}).status_code, 400)
        self.assertEqual(self.post(run['id']+'/cancel').json()['status'], 'cancelled')
        recheck.shutdown()
        self.assertIsNone(self.client.get('/api/jobs/1').json()['recheck'])
        with store.session(True) as db:
            db.execute("UPDATE recheck_runs SET status='running'")
        recheck.recover()
        self.assertEqual(self.client.get('/api/recheck').json()['runs'][0]['status'], 'failed')
        self.runner.assert_called_once()

    def test_missing_skills_and_incomplete_responses_fail_closed(self):
        self.items = []
        self.assertEqual(self.run_check()['status'], 'failed')
        self.skills.return_value = ([], '')
        self.assertEqual(self.post().status_code, 400)
        self.runner.assert_called_once()
