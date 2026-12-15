"""Start one workbench search from Codex, or read the latest result."""
import argparse
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import re
import sys
import time


HOST = '127.0.0.1'
ACTIVE = {'queued', 'running'}


def _line(value):
    return ''.join(c if c.isprintable() else ' ' for c in str(value)).strip()


def _request(port, path, payload=None):
    # Loopback only. Never follow redirects or retry a start request.
    with closing(HTTPConnection(HOST, port, timeout=30)) as conn:
        if payload is None:
            conn.request('GET', path)
        else:
            conn.request('POST', path, json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                         {'Content-Type': 'application/json', 'X-Compass': 'local'})
        response = conn.getresponse()
        if path == '/api/health':
            if response.status != 200 or response.read(64) != b'PhD Compass':
                raise ValueError('指定端口未检测到 PhD Compass。')
            return
        data = json.loads(response.read())
        if not isinstance(data, dict):
            raise ValueError('工作台响应格式异常。')
        if not 200 <= response.status < 300:
            detail = data.get('detail')
            if isinstance(detail, str):
                raise ValueError(_line(detail))
            raise ValueError(f'工作台拒绝请求（HTTP {response.status}），请检查工作台版本和参数。')
        return data


def _show(run):
    mode = '三技能联合检索' if run.get('mode') == 'skills' else '常规检索'
    print(f"{_line(run['batch'])} · {mode}", flush=True)
    state = run['status']
    if state in ACTIVE or state in ('failed', 'cancelled', 'preview'):
        print('历史预览，未入库。' if state == 'preview' else _line(run['message']))
        return int(state in ('failed', 'cancelled'))
    if state not in ('imported', 'empty'):
        raise ValueError('工作台返回了未识别的检索状态。')
    # A legacy preview may include valid but unselected jobs.
    added = set(run.get('imported_indices', []))
    items = run.get('items', [])
    print(f'检索返回 {len(items)} 个岗位，新增 {len(added)} 个。')
    for item in items:
        if item['index'] in added:
            print(f"- {_line(item['school'])} · {_line(item['title'])}")
            print(f"  {_line(item['url'])}")
    if (run.get('supplement') or {}).get('failed'):
        print('追加请求未完成，已保留首次检索的核验结果。')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='通过本地 PhD Compass 工作台联合检索并自动入池。')
    parser.add_argument('--port', type=int, default=8786, help='工作台端口，默认 8786')
    parser.add_argument('--limit', type=int, default=5, help='新增上限 1–15，默认 5')
    parser.add_argument('--focus', default='', help='本轮补充要求，最多 1200 字')
    parser.add_argument('--no-refill', action='store_true', help='关闭补搜，仍自动复核')
    parser.add_argument('--status', action='store_true', help='只查看最近一次检索，不发起新任务')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('端口范围为 1–65535')
    if not 1 <= args.limit <= 15 or len(args.focus) > 1200:
        parser.error('新增上限为 1–15，补充要求最多 1200 字')

    print(f'工作台 http://{HOST}:{args.port}/#pool', flush=True)
    try:
        _request(args.port, '/api/health')
        if args.status:
            runs = _request(args.port, '/api/pool')['runs']
            if not runs:
                print('暂无检索记录。')
                return 0
            return _show(runs[0])

        run = _request(args.port, '/api/pool/start', dict(mode='skills', limit=args.limit,
                       focus=args.focus.strip(), refill=not args.no_refill))
        run_id = run['id']
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', run_id):
            raise ValueError('工作台返回的任务编号无效。')
        print('已提交联合检索，可按 Ctrl+C 停止等待，工作台任务会继续。', flush=True)
        while run['status'] in ACTIVE:
            time.sleep(3)
            run = _request(args.port, f'/api/pool/{run_id}')
            if run['id'] != run_id:
                raise ValueError('工作台返回的检索记录与当前任务不符。')
        return _show(run)
    except KeyboardInterrupt:
        print('已停止等待，未发送取消请求。可用 --status 查看进度。', file=sys.stderr)
        return 130
    except (OSError, HTTPException):
        print('无法连接工作台。请确认 start.bat 已启动及端口正确，再用 --status 检查进度。', file=sys.stderr)
    except (json.JSONDecodeError, UnicodeError, KeyError, TypeError):
        print('工作台响应格式异常，请检查服务版本。', file=sys.stderr)
    except ValueError as exc:
        print(exc, file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
