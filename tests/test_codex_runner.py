"""Recorded event shapes, without network access or a real CLI."""
import io
import json
import threading
import unittest
from unittest.mock import Mock, patch

from app.services import codex_runner as runner
from tests.test_pool_import import candidate


def event(kind, **values):
    return {'type':'item.completed', 'item':{'type':kind, **values}}


def message(content):
    return event('agent_message', text=json.dumps(content), phase='final_answer')


def lookup(link):
    return event('web_search', action={'type':'open_page','url':link},
                 results=[{'type':'text_result', 'url':link, 'title':'Official vacancy'}])


class RunnerTests(unittest.TestCase):
    def stream(self, events, limit=5, code=0, stderr=b'', cancel=False):
        proc=Mock()
        proc.stdout=io.BytesIO(b''.join(json.dumps(e).encode()+b'\n' for e in events))
        proc.wait.return_value=code
        flag=threading.Event()
        if cancel:
            flag.set()
        self.searches=[]
        return runner._stream(proc,flag,self.searches.append,limit,io.BytesIO(stderr))

    def test_native_search_and_final_json_only(self):
        link=candidate()['url']
        result=self.stream([
            {'type':'turn.started'},
            {'type':'error','message':'Retrying'},
            event('agent_message', text='I will search...', phase='commentary'),
            event('web_search',action={'type':'search'}, results=[]),
            lookup(link+'?utm_medium=test'),
            message({'summary':'done', 'candidates':[candidate(),candidate()]}),
            {'type':'turn.completed'}
        ],limit=1)
        self.assertEqual(self.searches,[1,2])
        self.assertEqual(result['candidates'],[candidate()])

    def test_cli_reference_open_is_other_with_a_view_result(self):
        item = candidate()
        link = item['url']
        snippet = event('web_search',action={'type':'search'},
                        results=[{'ref_id':'turn0search6','url':link}])
        view = event('web_search',action={'type':'other'},
                     results=[{'ref_id':'turn1view0','url':link}])
        tail = [message({'summary':'ok','candidates':[item]}),{'type':'turn.completed'}]
        self.assertEqual(self.stream([snippet]+tail)['candidates'][0]['status'],'uncertain')
        self.assertEqual(self.stream([snippet,view]+tail)['candidates'][0]['status'],'open')

    def test_unseen_url_is_review_only(self):
        result=self.stream([lookup('https://another.example/test'),
                            message({'summary':'done','candidates':[candidate()]}),
                            {'type':'turn.completed'}])
        self.assertEqual(result['candidates'][0]['status'],'uncertain')

    def test_offline_and_partial_answers_are_rejected(self):
        final=message({'summary':'done','candidates':[]})
        for events in [[final,{'type':'turn.completed'}],[lookup('https://example.org/job'),final],
                       [lookup('https://example.org/job'),message({}),{'type':'turn.completed'}]]:
            with self.assertRaises(ValueError):
                self.stream(events)

    def test_cancel_and_failed_run_never_publish_stderr(self):
        with self.assertRaisesRegex(ValueError,'取消'):
            self.stream([],cancel=True)
        with self.assertRaisesRegex(ValueError,'额度') as err:
            self.stream([{'type':'turn.failed','error':{'message':'usage_limit_reached'}}],
                        code=1,stderr=b'PRIVATE_TEST')
        self.assertNotIn('PRIVATE_TEST',str(err.exception))

    def test_only_requested_context_fields_and_fixed_launch_options(self):
        prompt=runner._prompt(dict(increase=['Urban Planning'],explicit={'hard':'带薪'},
                                   raw='PRIVATE_TEST',jobs=['NO_EXPORT']), 'only paid',3)
        self.assertIn('Urban Planning',prompt)
        self.assertIn('带薪',prompt)
        self.assertIn('留空字符串',prompt)
        self.assertIn('不写占位',prompt)
        self.assertIn('未知用 unknown',prompt)
        self.assertNotIn('PRIVATE_TEST',prompt)
        self.assertNotIn('NO_EXPORT',prompt)
        cmd=runner._command('codex','output.json')
        self.assertIn('--search',cmd)
        self.assertIn('read-only',cmd)
        self.assertIn('--ephemeral',cmd)
        self.assertEqual(cmd[-1],'-')
        self.assertNotIn('only paid',cmd)
        schema=runner.schema()['properties']['candidates']['items']
        self.assertEqual(set(schema['required']),set(candidate()))
        self.assertFalse(schema['additionalProperties'])

    def test_missing_cli_is_not_ready(self):
        with patch.object(runner,'_executable',return_value=None):
            self.assertFalse(runner._detect()['ready'])

    def test_joint_guidance_applies_to_search_review_and_refill(self):
        ctx = dict(mode='skills', _skill_rules='LOCAL_RULE_BLOCK', explicit={'hard':'有薪'},
                   skills=[{'test':'META_ONLY'}], raw='NOT_SHARED')
        with patch.object(runner, '_execute', return_value=dict(candidates=[candidate()])) as execute:
            runner.run(ctx, '教学', 5, threading.Event(), Mock())
            runner.verify([candidate()], '教学', threading.Event(), Mock(), context=ctx)
            runner.verify([], '教学', threading.Event(), Mock(), context=ctx, gap=1)
            for call in execute.call_args_list:
                prompt = call.args[0]
                self.assertTrue(call.kwargs['skills'])
                self.assertEqual(prompt.count('LOCAL_RULE_BLOCK'), 1)
                self.assertIn('有薪', prompt)
                self.assertIn('留空字符串', prompt)
                self.assertIn('无法证明满足用 unknown', prompt)
                self.assertNotIn('META_ONLY', prompt)
                self.assertNotIn('NOT_SHARED', prompt)
        with self.assertRaisesRegex(ValueError, '未加载'):
            runner._prompt(dict(mode='skills'), '', 5)
        spec = runner.schema(True)['properties']['candidates']['items']
        self.assertIn('assessment', spec['required'])
        assessment = spec['properties']['assessment']
        self.assertFalse(assessment['additionalProperties'])
        self.assertEqual(set(assessment['required']), set(assessment['properties']))

    def test_joint_screen_requires_fresh_evidence_and_application_route(self):
        link = candidate()['url']
        institute = 'https://university.example/jobs/1'
        def check(visited=(link,), **overrides):
            assessment = dict(kind='direct_vacancy', source='official', authority_url=link,
                              department='Lab', route='在线提交', funding_type='unknown', hard_check='pass')
            assessment.update(overrides)
            text = json.dumps(dict(summary='', candidates=[candidate(assessment=assessment)]))
            result = runner._result(text, set(map(runner._url_key, visited)), 1, 1, skills=True)
            return result['candidates'][0]
        row = check(department='')
        self.assertEqual(row['status'], 'open')
        self.assertEqual(row['skill_checks'], '博士岗位 · 官方公告 · 符合本轮硬性条件\n申请途径　在线提交')
        self.assertIn('院系与授位　Lab', check()['skill_checks'])
        for placeholder in ('', '待审核', '待核实', '待确认', '申请途径待定。', '公告未说明', ' TBD ', '—'):
            with self.subTest(placeholder=placeholder):
                row = check(department=placeholder, route=placeholder)
                self.assertEqual(row['status'], 'uncertain')
                self.assertIn('申请途径', row['screen_note'])
                self.assertEqual(row['skill_checks'], '博士岗位 · 官方公告 · 符合本轮硬性条件')
        self.assertEqual(check(route='在线提交，等待审核')['status'], 'open')
        self.assertEqual(check(())['status'], 'uncertain')
        self.assertEqual(check(kind='signal')['status'], 'lead')
        self.assertEqual(check(hard_check='fail')['status'], 'excluded')
        for changes in [dict(hard_check='unknown'), dict(route='未知'), dict(source='uncertain'),
                        dict(funding_type='salary'), dict(source='designated'), dict(authority_url=institute),
                        dict(source='designated', authority_url=institute)]:
            with self.subTest(**changes):
                row = check(**changes)
                self.assertEqual(row['status'], 'uncertain')
                self.assertTrue(row['screen_note'])
        item = check((link,institute), source='designated', authority_url=institute)
        self.assertEqual(item['status'], 'open')
        self.assertIn(institute, item['skill_checks'])
        self.assertNotIn('assessment', item)
        for bad in (None, {}, {'source': 'unknown'}):
            with self.assertRaisesRegex(ValueError, '核验'):
                runner._result(json.dumps(dict(summary='', candidates=[candidate(assessment=bad)])),
                               {runner._url_key(link)}, 1, 1, skills=True)

    def test_followup_requires_a_fresh_page_visit_and_keeps_original_match(self):
        first = candidate(evidence='资料有冲突', status='uncertain', reason='LOCAL_MATCH_ONLY',
                          private_note='LOCAL_NOTE_ONLY')
        updated = candidate(score=4, reason='unrelated', url='https://campus.example/jobs/1/apply')
        tail = [message(dict(summary='', candidates=[updated])), {'type':'turn.completed'}]
        for event_, status in [(lookup(first['url']), 'uncertain'), (lookup(updated['url']), 'open')]:
            with patch.object(runner, '_execute', return_value=self.stream([event_] + tail)) as call:
                result, = runner.verify([first], '实验', threading.Event(), self.searches.append)
            self.assertEqual((result['status'],result['score'],result['reason']),
                             (status,first['score'],first['reason']))
            prompt = call.call_args.args[0]
            self.assertIn(first['url'], prompt)
            self.assertIn('资料有冲突', prompt)
            self.assertNotIn('LOCAL_MATCH_ONLY', prompt)
            self.assertNotIn('LOCAL_NOTE_ONLY', prompt)

    def test_followup_cannot_substitute_another_opportunity_or_omit_a_row(self):
        with patch.object(runner, '_execute') as execute:
            execute.return_value = dict(candidates=[candidate(external_id='OTHER')])
            result, = runner.verify([candidate()], '', threading.Event(), Mock())
            self.assertEqual(result['status'], 'uncertain')
            self.assertEqual(result['external_id'], candidate()['external_id'])
            execute.return_value = dict(candidates=[])
            with self.assertRaisesRegex(ValueError,'数量'):
                runner.verify([candidate()], '', threading.Event(), Mock())

    def test_refill_is_bounded_and_filters_first_pass_data_and_undocumented_sources(self):
        ctx = dict(fresh=True, increase=['HCI'], combinations=[['Education','Learning Sciences']],
                   explicit={'hard':'全奖'}, private='EXCLUDE_ME')
        old = candidate(title='Previously returned', private='NOTE_ONLY', reason='RANK_ONLY')
        self.assertIn('30 天', runner._prompt(ctx, '', 4))
        newer = candidate(title='Replacement', url='https://campus.example/job/456')
        events = [lookup(old['url']),message(dict(summary='',candidates=[newer])),{'type':'turn.completed'}]
        with patch.object(runner, '_execute', return_value=self.stream(events)) as execute:
            result, = runner.verify([], '教学', threading.Event(), Mock(), context=ctx, exclude=[old], gap=1)
            self.assertEqual(result['status'],'uncertain')
            prompt, limit, *_ = execute.call_args.args
            self.assertEqual(limit,1)
            for token in ('Previously returned','全奖','HCI','教学','Education','Learning Sciences'):
                self.assertIn(token, prompt)
            for token in ('NOTE_ONLY','RANK_ONLY','EXCLUDE_ME',old['url']):
                self.assertNotIn(token,prompt)
