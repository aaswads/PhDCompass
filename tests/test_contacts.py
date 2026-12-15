"""Private contact records are versioned, local and separate from source data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import database as store
from app.main import app
from app.services import contacts


class ContactTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(store, 'DB_PATH', root/'data'/'contacts.sqlite3'))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1'))
        with store.session(True) as db:
            for i in (1, 2):
                db.execute("""INSERT INTO jobs (id, data, created_at, updated_at, state, track)
                              VALUES(?,?,?,?,'shortlist','lead')""",
                           (i, store.dump(dict(school='Example', title='Project '+str(i), advisor='A')),
                            store.now(), store.now()))
        self.fields = dict.fromkeys(contacts.Profile.model_fields, '')
        self.headers = {'X-Compass': 'local'}

    def read(self, i=1):
        return self.client.get('/api/contacts/'+str(i)).json()

    def post(self, action, i=1, status=200, version=None, **kwargs):
        if version is None:
            version = self.read(i)['profile']['version']
        response = self.client.post('/api/contacts/'+str(i), headers=self.headers,
                                    json=dict(action=action, version=version, **kwargs))
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def summary(self):
        return self.client.get('/api/state').json()['jobs'][0]['contact_summary']

    def test_private_notes_and_factual_summary(self):
        initial = self.read()
        self.assertEqual(initial['profile']['version'], 0)
        self.assertEqual(initial['logs'], [])
        self.assertEqual(initial['profile']['name'], '')
        values = dict(self.fields, name='Dr A', email='private@example.org', url='https://example.org/a',
                      subject='PhD', body='PrivateLetter', notes='PrivateNotes', next_on='2029-10-10')
        self.post('save', profile=values)
        self.assertEqual(self.read()['profile'], dict(values, job_id=1, version=1))
        self.assertFalse(self.read(2)['profile']['body'])
        self.post('log', kind='note', happened_on='2020-10-11', notes='PersonalRecord')
        self.assertDictEqual(self.summary(), dict(count=0, last_on='', configured=True, has_draft=True,
                                                  next_on='2029-10-10'))
        for endpoint in ('state','jobs/1','export/json','export/csv','export/profile'):
            r = self.client.get('/api/'+endpoint)
            self.assertEqual(r.status_code,200)
            for private in ('PrivateLetter','PrivateNotes','PersonalRecord','private@example.org'):
                self.assertNotIn(private.encode(),r.content)
        with store.session() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT plan FROM jobs WHERE id=1').fetchone()[0],'')
            self.assertEqual(db.execute('SELECT count(*) FROM pool_runs').fetchone()[0],0)

    def test_contact_chronology_edit_and_undo(self):
        self.post('log', kind='received', person='Dr B', notes='Reply', happened_on='2022-01-12')
        self.post('log', kind='sent', person='Dr A', notes='First', happened_on='2021-12-30')
        events = self.read()['logs']
        self.assertEqual([row['notes'] for row in events], ['Reply','First'])
        self.assertEqual(self.summary()['count'], 2)
        key = events[0]['id']
        self.post('log', id=key, kind='meeting', person='Dr C', notes='Correction', happened_on='2022-01-14')
        self.assertEqual(self.read()['logs'][0]['notes'],'Correction')
        self.assertEqual(self.summary()['last_on'],'2022-01-14')
        self.post('undo',id=key)
        self.assertEqual(self.summary()['count'],1)
        self.assertEqual(self.summary()['last_on'],'2021-12-30')
        self.post('undo',id=key,status=400)
        self.post('restore',id=key)
        self.assertEqual(self.summary()['count'],2)

    def test_follow_up_is_not_an_email_and_undo_respects_rescheduling(self):
        self.post('save', profile=dict(self.fields,next_on='2029-01-31'))
        self.post('complete')
        self.assertEqual(self.summary()['next_on'],'')
        self.assertEqual(self.summary()['count'],0)
        event=self.read()['logs'][0]
        self.assertEqual(event['kind'],'completed')
        self.post('undo',id=event['id'])
        self.assertEqual(self.summary()['next_on'],'2029-01-31')
        self.post('restore',id=event['id'])
        self.assertEqual(self.summary()['next_on'],'')
        self.post('save',profile=dict(self.fields,next_on='2029-02-01'))
        self.post('undo',id=event['id'])
        self.assertEqual(self.summary()['next_on'],'2029-02-01')
        self.post('save',profile=self.fields)
        self.assertEqual(self.summary()['next_on'],'')

    def test_other_job_and_stale_edits_blocked(self):
        self.post('log',kind='sent',happened_on='2024-01-01',notes='Keep')
        key=self.read()['logs'][0]['id']
        self.post('log',i=2,status=400,id=key,kind='sent',happened_on='2024-01-01',notes='Edit')
        self.post('undo',i=2,id=key,status=400)
        self.post('save',version=0,profile=self.fields,status=409)
        self.assertEqual(self.read()['logs'][0]['notes'],'Keep')
        self.assertEqual(self.read(2)['profile']['version'],0)
        self.post('save',i=3,version=0,profile=self.fields,status=404)

    def test_validation_and_write_guard(self):
        self.assertEqual(self.client.post('/api/contacts/1',json={}).status_code,403)
        for invalid in [dict(email='a@@b'),dict(url='javascript:alert(1)'),dict(url='http://a@b'),
                        dict(next_on='2025-02-29'),dict(next_on='03-03'),dict(name='A\nBCC'),
                        dict(body='x'*20001),dict(unexpected=1)]:
            self.post('save',profile=dict(self.fields,**invalid),status=422)
        self.post('log',kind='sent',notes='Future',happened_on='2999-01-01',status=400)
        self.post('log',kind='sent',notes='Bad date',happened_on='2025-02-29',status=400)
        self.post('log',kind='sent',notes=' ',happened_on='2024-01-01',status=422)
        self.post('complete',status=400)
        self.assertEqual(self.read()['profile']['version'],0)
        self.assertFalse(self.summary()['configured'])

    def test_backup_and_restore(self):
        self.post('save',profile=dict(self.fields,body='First'))
        self.post('log',kind='meeting',notes='Seminar',happened_on='2024-02-01')
        before = self.read()
        backup = self.client.post('/api/backup',headers=self.headers).json()
        self.post('save',profile=dict(self.fields,body='Revised'))
        response = self.client.post('/api/restore',headers=self.headers,json=dict(backup,confirm=True))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.read(),before)
