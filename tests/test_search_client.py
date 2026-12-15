"""Offline CLI tests. All HTTP calls and waits are replaced by test doubles."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import unittest
from unittest.mock import Mock, patch

from app import search


def reply(data=b'PhD Compass', status=200):
    response = Mock(status=status)
    response.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    return response


def run_record(state, **fields):
    return dict(id='test-run', batch='test-batch', status=state, message='模拟进度', **fields)


class SearchClientTests(unittest.TestCase):
    def setUp(self):
        self.http = self.enterContext(patch.object(search, 'HTTPConnection'))
        self.conn = self.http.return_value
        self.sleep = self.enterContext(patch.object(search.time, 'sleep'))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(redirect_stderr(io.StringIO()))

    def paths(self):
        return [call.args[:2] for call in self.conn.request.call_args_list]

    def test_start_once_then_poll_only_submitted_run(self):
        self.conn.getresponse.side_effect = [
            reply(), reply(run_record('queued')), reply(run_record('running')),
            reply(run_record('imported', mode='skills', imported_indices=[1], items=[
                dict(index=0, title='不应输出'),
                dict(index=1, school='测试大学', title='博士岗位', url='https://example.org/1'),
            ])),
        ]
        self.assertEqual(search.main([]), 0)
        self.assertEqual(self.paths(), [
            ('GET', '/api/health'), ('POST', '/api/pool/start'),
            ('GET', '/api/pool/test-run'), ('GET', '/api/pool/test-run'),
        ])
        for call in self.http.call_args_list:
            self.assertEqual(call.args, ('127.0.0.1', 8786))
        body, headers = self.conn.request.call_args_list[1].args[2:]
        self.assertEqual(json.loads(body), dict(mode='skills', limit=5, focus='', refill=True))
        self.assertEqual(headers['X-Compass'], 'local')
        output = self.output.getvalue()
        for text in ('三技能联合检索', '新增 1 个', '博士岗位', 'https://example.org/1', '8786/#pool'):
            self.assertIn(text, output)
        self.assertNotIn('不应输出', output)

    def test_interrupt_does_not_cancel_or_restart(self):
        self.conn.getresponse.side_effect = [reply(), reply(run_record('running'))]
        self.sleep.side_effect = KeyboardInterrupt
        args = ['--limit', '10', '--focus', ' 仅欧洲 ', '--port', '9001', '--no-refill']
        self.assertEqual(search.main(args), 130)
        self.assertEqual(self.paths(), [('GET', '/api/health'), ('POST', '/api/pool/start')])
        self.assertEqual(self.http.call_args.args, ('127.0.0.1', 9001))
        self.assertEqual(json.loads(self.conn.request.call_args.args[2]),
                         dict(mode='skills', limit=10, focus='仅欧洲', refill=False))
        self.assertIn('--status', self.errors.getvalue())

    def test_status_is_read_only_including_old_runs(self):
        for records, expected in [([], '暂无'), ([run_record('running')], '模拟进度'),
                                  ([run_record('preview')], '未入库'),
                                  ([run_record('empty')], '新增 0')]:
            with self.subTest(expected=expected):
                self.conn.reset_mock()
                self.conn.getresponse.side_effect = [reply(), reply(dict(runs=records))]
                self.assertEqual(search.main(['--status']), 0)
                self.assertEqual(self.paths(), [('GET', '/api/health'), ('GET', '/api/pool')])
                self.assertIn(expected, self.output.getvalue())
                self.sleep.assert_not_called()

    def test_offline_redirect_or_unknown_service_never_receives_focus(self):
        for response in [OSError(), reply(status=302), reply(b'not the workbench')]:
            with self.subTest(response=response):
                self.conn.reset_mock()
                self.conn.getresponse.side_effect = [response]
                self.assertEqual(search.main(['--focus', 'PRIVATE']), 1)
                self.assertEqual(self.paths(), [('GET', '/api/health')])
                self.assertNotIn('PRIVATE', self.errors.getvalue())

    def test_rejected_start_or_lost_connection_never_retries(self):
        for response in [reply({'detail': '技能未就绪'}, 400), reply(b'not JSON'), TimeoutError()]:
            with self.subTest(response=response):
                self.conn.reset_mock()
                self.conn.getresponse.side_effect = [reply(), response]
                self.assertEqual(search.main([]), 1)
                self.assertEqual(self.paths(), [('GET', '/api/health'), ('POST', '/api/pool/start')])
        self.assertIn('技能未就绪', self.errors.getvalue())

    def test_invalid_args_never_connect(self):
        for args in [['--port', '0'], ['--port', '65536'], ['--limit', '16'], ['--focus', '字'*1201]]:
            with self.assertRaises(SystemExit):
                search.main(args)
        self.http.assert_not_called()
