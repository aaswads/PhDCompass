"""Start the local workspace. FastAPI initializes the database on startup."""
import argparse
import socket
import threading
import time
import urllib.request
import webbrowser


def open_when_ready(url):
    for _ in range(60):
        try:
            with urllib.request.urlopen(url, timeout=1):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.25)


if __name__ == '__main__':
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--port', type=int, default=8786)
    args = parser.parse_args()
    url = f'http://127.0.0.1:{args.port}/'
    with socket.socket() as probe:
        try:
            probe.bind(('127.0.0.1', args.port))
        except OSError:
            # Never open an unrelated local service in the user's browser.
            try:
                import http.client
                client = http.client.HTTPConnection('127.0.0.1', args.port, timeout=2)
                client.request('GET', '/api/health')
                active = client.getresponse().read(64) == b'PhD Compass'
                client.close()
            except (OSError, http.client.HTTPException):
                active = False
            if not active:
                print(f'端口 {args.port} 不可用，请运行 start.bat --port {args.port + 1}')
                raise SystemExit(1)
            print('PhD Compass 已在运行', url)
            if not args.no_browser:
                webbrowser.open(url)
            raise SystemExit()
    if not args.no_browser:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    print(f'PhD Compass   {url}   按 Ctrl+C 停止服务。')
    uvicorn.run('app.main:app', host='127.0.0.1', port=args.port, access_log=False)
