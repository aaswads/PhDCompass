"""Exercise material actions, private files, backup and queue integration in a temporary DB."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

from app import database as store
from app.main import app
from app.services import materials


class MaterialsTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(store, 'DB_PATH', root/'data'/'test.sqlite3'))
        self.client = self.enterContext(TestClient(app, base_url='http://127.0.0.1', headers={'X-Compass':'local'}))
        with store.session(True) as db:
            for i in (1, 2):
                db.execute("""INSERT INTO jobs(id,data,state,created_at,updated_at,eligible)
                              VALUES(?,?,'shortlist',?,?,1)""",
                           (i, store.dump({'title':'Application '+str(i),'school':'Example','score':8}),
                            store.now(), store.now()))

    def items(self, job=1):
        r = self.client.get(f'/api/materials/{job}')
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()['items']

    def send(self, path, **data):
        r = self.client.post('/api/materials/'+path, json=data)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def attach(self, name='简历.pdf', body=b'private-file-contents', item=1, job=1):
        return self.client.post(f'/api/materials/{job}/{item}/files', files={'file':(name,body)})

    def test_checklist_and_partial_progress_do_not_replace_manual_status(self):
        self.assertEqual(self.items(), [])
        self.client.post('/api/today', json={'id':1, 'action':'ready'}).raise_for_status()
        self.send('1/add', names=['CV','研究计划'])
        self.send('1/1/check', done=True)
        self.send('1/1/edit', name='学术简历', note='两页\n英文学术简历')
        rows = self.items()
        self.assertEqual((rows[0]['name'],rows[0]['done'],rows[0]['note']),('学术简历',True,'两页\n英文学术简历'))
        self.assertFalse(rows[1]['done'])
        j1,j2 = self.client.get('/api/state').json()['jobs']
        self.assertEqual(j1['materials_summary'], dict(done=1,total=2,files=0))
        self.assertEqual(j2['materials_summary'], dict(done=0,total=0,files=0))
        self.assertEqual(j1['guide']['ready'],0)
        self.assertEqual(next(f['value'] for f in j1['guide']['factors'] if f['name']=='材料进度'),50)
        self.assertEqual(self.client.post('/api/today',json={'id':1,'action':'clear'}).status_code,400)
        self.send('1/2/check',done=True)
        self.assertEqual(self.client.get('/api/state').json()['jobs'][0]['guide']['ready'],1)
        self.send('1/1/check',done=False)
        self.assertFalse(self.items()[0]['done'])
        self.send('1/1/remove',confirm=True)
        self.send('1/2/remove',confirm=True)
        self.assertEqual(self.client.get('/api/state').json()['jobs'][0]['guide']['ready'],1)
        with store.session() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT ready FROM daily_actions WHERE job_id=1').fetchone()[0],1)

    def test_invalid_and_duplicate_batches_are_atomic(self):
        self.send('1/add',names=['CV'])
        for names in ([],['CV','new'],['new','cv'],['new','NEW'],['\t '],['a'*161],['a\x00b']):
            self.assertIn(self.client.post('/api/materials/1/add',json={'names':names}).status_code,(400,422))
        self.assertEqual(len(self.items()),1)
        self.assertEqual(self.client.post('/api/materials/1/1/check',json={'done':'0'}).status_code,422)
        self.assertEqual(self.client.post('/api/materials/9/add',json={'names':['x']}).status_code,404)
        self.assertEqual(self.client.get('/api/materials/9').status_code,404)
        self.send('2/add',names=['CV'])
        self.assertEqual(len(self.items(2)),1)

    def test_file_versions_and_explicit_completion(self):
        self.send('1/add',names=['CV'])
        first = self.attach().json()['id']
        self.assertEqual(self.attach(name='duplicate.pdf').status_code,400)
        second = self.attach(body=b'next').json()['id']
        result = self.items()[0]
        self.assertFalse(result['done'])
        self.assertEqual([f['id'] for f in result['files']],[second,first])
        summary = self.client.get('/api/jobs/1').json()['materials_summary']
        self.assertEqual(summary,dict(total=1,done=0,files=2))
        download = self.client.get(f'/api/materials/1/1/files/{first}')
        self.assertEqual(download.content,b'private-file-contents')
        self.assertEqual(download.headers['content-type'],'application/octet-stream')
        self.assertIn("attachment; filename*=UTF-8''",download.headers['content-disposition'])
        self.assertEqual(download.headers['x-content-type-options'],'nosniff')
        self.send('1/1/check',done=True)
        self.send(f'1/1/files/{second}/remove',confirm=True)
        item = self.items()[0]
        self.assertTrue(item['done'])
        self.assertEqual(len(item['files']),1)

    def test_file_guards(self):
        self.send('1/add',names=['CV'])
        for name in ('../x.pdf','x/abc.pdf','NUL.pdf','x.pdf.exe','x.html','x\u202egpj.pdf','foo:bar.pdf'):
            self.assertEqual(self.attach(name=name).status_code,400,name)
        self.assertEqual(self.attach(body=b'').status_code,400)
        with patch.object(materials,'MAX_BYTES',6):
            self.assertEqual(self.attach(body=b'1234567').status_code,413)
            self.assertEqual(self.attach(body=b'123456').status_code,200)
        self.assertEqual(len(self.items()[0]['files']),1)

    def test_files_and_records_are_scoped_to_application_and_item(self):
        self.send('1/add',names=['CV','研究计划'])
        self.send('2/add',names=['CV'])
        self.attach().raise_for_status()
        self.assertEqual(self.attach(job=2).status_code,404)
        for path in ['2/1','1/2','2/3']:
            url='/api/materials/'+path+'/files/1'
            self.assertEqual(self.client.get(url).status_code,404)
            self.assertEqual(self.client.post(url+'/remove',json={'confirm':True}).status_code,404)
        self.assertEqual(self.client.post('/api/materials/2/1/check',json={'done':True}).status_code,404)
        self.assertEqual(self.client.post('/api/materials/2/1/remove',json={'confirm':True}).status_code,404)
        self.assertFalse(self.items()[0]['done'])
        self.assertEqual(len(self.items()[0]['files']),1)

    def test_delete_requires_confirmation_and_expected_attachment_set(self):
        self.send('1/add',names=['CV'])
        self.attach().raise_for_status()
        for url in ('1/1/remove','1/1/files/1/remove'):
            self.assertEqual(self.client.post('/api/materials/'+url,json={'confirm':False}).status_code,400)
        self.assertEqual(self.client.post('/api/materials/1/1/remove',json={'confirm':True}).status_code,409)
        self.send('1/1/remove',confirm=True,file_ids=[1])
        self.assertEqual(self.items(),[])
        with store.session() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM material_files').fetchone()[0],0)
            self.assertEqual(list(db.execute('PRAGMA foreign_key_check')),[])

    def test_only_full_backup_contains_private_materials(self):
        self.send('1/add',names=['CV'],note='nonpublic-note')
        self.attach(name='private-label.pdf').raise_for_status()
        for route in ('state','jobs/1','export/json','export/csv','export/xlsx','export/profile','export/report'):
            response=self.client.get('/api/'+route)
            self.assertEqual(response.status_code,200)
            raw=response.content
            if route=='export/xlsx':
                with ZipFile(io.BytesIO(raw)) as z:
                    raw=b''.join(z.read(path) for path in z.namelist())
            for text in (b'private-file-contents',b'nonpublic-note',b'private-label.pdf'):
                self.assertNotIn(text,raw)
        name=self.client.post('/api/backup').json()['name']
        self.send('1/1/remove',confirm=True,file_ids=[1])
        self.client.post('/api/restore',json={'confirm':True,'name':name}).raise_for_status()
        self.assertEqual(self.items()[0]['note'],'nonpublic-note')
        self.assertEqual(self.client.get('/api/materials/1/1/files/1').content,b'private-file-contents')
