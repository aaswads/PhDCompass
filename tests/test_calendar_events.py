"""Projection, date semantics and private reminders on a throwaway workspace."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database as store
from app.main import app
from app.services import guidance, calendar_events
from app.services.timezones import BEIJING


class CalendarTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(store, 'DB_PATH', root / 'data' / 'test.sqlite3'))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1',
                                                  headers={'X-Compass':'local'}))
        self.day = guidance.today().isoformat()
        self.path = '/api/calendar/reminders'
        with store.session(True) as db:
            for i in (1,2,3):
                db.execute("""INSERT INTO jobs(id, data, state, created_at, updated_at)
                              VALUES(?,?,?,?,?)""", (i,store.dump(dict(school='Example',title=str(i),score=10-i)),
                                                     'archived' if i==3 else 'shortlist',store.now(),store.now()))

    def state(self):
        return self.client.get('/api/state').json()['jobs']

    def add(self, job=2):
        r = self.client.post(self.path,json=dict(job_id=job,day=self.day,title='Private reminder'))
        self.assertEqual(r.status_code, 200, r.text)
        return self.path+'/'+str(r.json()['id'])

    def test_projection_preserves_missing_year_and_beijing_dates(self):
        now = datetime(2026,12,15,12,tzinfo=BEIJING)
        job = dict(application='未申请', deadline_nodes=[
            dict(kind='申请',date='2026-12-15',time='23:59',timezone='EST',note=''),
            dict(kind='推荐信',date='12-13',note=''),
            dict(kind='导师',date='2026-12-19',note='日期存疑'),
            dict(kind='奖学金',date='2026-12-20',note=''),
            dict(kind='申请',date='',note='全年')])
        nodes = calendar_events._calendar_nodes(job,now)
        self.assertEqual([n['day'] for n in nodes], ['2026-12-16','12-13','2026-12-20'])
        self.assertEqual((nodes[0]['time'],nodes[0]['local']),('12:59','2026-12-15 23:59'))
        job['application']='已申请'
        self.assertEqual(len(calendar_events._calendar_nodes(job,now)),2)
        job['recheck']={'status':'closed'}
        self.assertFalse(calendar_events._calendar_nodes(job,now))

    def test_edit_toggle_version_and_delete(self):
        path = self.add()
        def snapshot():
            return self.state()[1]['reminders'][0]
        item = snapshot()
        original = dict(job_id=2, version=item['version'], action='done')
        self.assertEqual(self.client.post(path,json={**original,'job_id':1}).status_code,409)
        self.client.post(path,json=dict(job_id=2,action='edit',day=self.day,title='Edited',
                                        version=item['version'])).raise_for_status()
        self.assertEqual(self.client.post(path,json=original).status_code,409)
        self.assertEqual(snapshot()['title'],'Edited')
        for op,done in [('done',True),('reopen',False),('delete',None)]:
            self.client.post(path,json=dict(job_id=2,action=op,version=snapshot()['version'])).raise_for_status()
            if done is not None:
                self.assertIs(snapshot()['done'],done)
        self.assertEqual(self.state()[1]['reminders'],[])

    def test_private_reminder_ranks_job_but_does_not_submit_or_clear_it(self):
        self.add()
        j = self.state()[1]
        self.assertEqual(j['guide']['rank'],1)
        self.assertEqual(j['guide']['step'],'Private reminder')
        self.client.post('/api/today',json=dict(id=2,action='done')).raise_for_status()
        j = self.state()[1]
        self.assertFalse(j['guide']['active'])
        self.assertFalse(j['reminders'][0]['done'])
        self.assertEqual(j['application'],'未申请')
        for fmt in ('json','csv','report','profile'):
            self.assertNotIn('Private reminder',self.client.get('/api/export/'+fmt).text)

    def test_explicit_deadline_wins_and_follow_up_does_not_reopen_blocked_job(self):
        self.add()
        node = dict(kind='申请',date=self.day,note='')
        with store.session(True) as db:
            db.execute('UPDATE jobs SET milestones=? WHERE id=1',(store.dump([node]),))
            db.execute("INSERT INTO contact_profiles(job_id,next_on) VALUES(2,?)",(self.day,))
        first,second,_ = self.state()
        self.assertEqual(first['guide']['rank'],1)
        self.assertEqual(second['guide']['attention'],self.day)
        with store.session(True) as db:
            db.execute('UPDATE jobs SET eligible=0 WHERE id=2')
        self.assertFalse(self.state()[1]['guide']['active'])

    def test_invalid_reminders(self):
        base=dict(job_id=1,day=self.day,title='Example')
        for values in (dict(day='12-15'),dict(day='2027-02-29'),dict(title='   '),
                       dict(title='A\nB'),dict(job_id=3),dict(job_id=999),dict(job_id=False)):
            self.assertIn(self.client.post(self.path,json={**base,**values}).status_code,(400,422))
        self.assertFalse(any(j['reminders'] for j in self.state()))

    def test_v5_migration_and_recovery_preserve_private_tasks(self):
        with store.session(True) as db:
            for table in ('calendar_reminders','contact_logs','contact_profiles','material_files','material_items'):
                db.execute('DROP TABLE '+table)
            db.execute('PRAGMA user_version=5')
        before=self.client.post('/api/backup').json()['name']
        store.init_db()
        self.add()
        self.client.post('/api/materials/2/add',json={'names':['CV']}).raise_for_status()
        next_day=(guidance.today()+timedelta(days=1)).isoformat()
        with store.session(True) as db:
            db.execute("INSERT INTO contact_profiles(job_id,next_on) VALUES(2,?)",(next_day,))
        saved=self.client.post('/api/restore',json=dict(name=before,confirm=True)).json()['saved']
        self.assertFalse(self.state()[1]['reminders'])
        self.client.post('/api/restore',json=dict(name=saved,confirm=True)).raise_for_status()
        job=self.state()[1]
        self.assertEqual(job['reminders'][0]['title'],'Private reminder')
        self.assertEqual(job['contact_summary']['next_on'],next_day)
        self.assertEqual(job['materials_summary']['total'],1)
