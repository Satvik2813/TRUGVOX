"""TRUGVOX desktop launcher: open the app, choose Online or Offline, then continue to the dashboard.

Double-click TRUGVOX.cmd (or run this file). The launcher serves a local mode chooser at
http://127.0.0.1:8765, starts the TRUGVOX backend on http://127.0.0.1:8000 in the chosen mode
(via scripts/start.ps1 or scripts/start-online.ps1), and can switch modes by restarting it.
Nothing is deployed; everything runs on this computer.
"""
import html
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('TRUGVOX_DATA') or Path.home() / '.trugvox')
LAUNCHER_PORT = int(os.environ.get('TRUGVOX_LAUNCHER_PORT', '8765'))
APP_PORT = int(os.environ.get('TRUGVOX_PORT', '8000'))
LAUNCHER_URL = f'http://127.0.0.1:{LAUNCHER_PORT}'
APP_URL = f'http://127.0.0.1:{APP_PORT}'
# Variables that must never leak into an offline backend.
ONLINE_ONLY = ('GROQ_', 'NVIDIA_', 'OPENROUTER_', 'SUPABASE_', 'GOOGLE_', 'TRUGVOX_ONLINE', 'TRUGVOX_SYNC', 'TRUGVOX_TRANSCRIPTION',
               'TRUGVOX_GOOGLE', 'TRUGVOX_SUPABASE', 'TRUGVOX_REALTIME', 'TRUGVOX_ORGANIZATION', 'TRUGVOX_MODE')


class Backend:
    def __init__(self):
        self.process, self.mode, self.lock = None, None, threading.Lock()

    def stop(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/T', '/F', '/PID', str(self.process.pid)], capture_output=True)
                else:
                    self.process.terminate()
                self.process.wait(timeout=20)
            self.process, self.mode = None, None

    def start(self, mode):
        self.stop()
        script = ROOT / 'scripts' / ('start-online.ps1' if mode == 'online' else 'start.ps1')
        env = {k: v for k, v in os.environ.items() if not k.startswith(ONLINE_ONLY)}
        env.update(TRUGVOX_PORT=str(APP_PORT), TRUGVOX_LAUNCHER_URL=LAUNCHER_URL)
        with self.lock:
            self.process = subprocess.Popen(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script)],
                                            cwd=ROOT, env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.mode = mode

    def health(self):
        try:
            with urllib.request.urlopen(APP_URL + '/api/v1/health', timeout=2) as response:
                return json.loads(response.read())
        except Exception:
            return None


backend = Backend()


def readiness():
    secrets = {}
    online_env = DATA / 'online.env'
    if online_env.exists():
        for line in online_env.read_text(encoding='utf-8-sig').splitlines():
            key, delimiter, value = line.partition('=')
            if delimiter and key.strip().isidentifier() and value.strip():
                secrets[key.strip()] = value.strip()
    secrets.update({key: value for key, value in os.environ.items() if value and key.startswith(ONLINE_ONLY)})
    choice = secrets.get('TRUGVOX_ONLINE_ANALYSIS')
    if choice == 'nvidia':
        cloud_ready = (bool(secrets.get('NVIDIA_API_KEY')) and secrets.get('NVIDIA_FREE_QUOTA_CONFIRMED') == '1'
                       and secrets.get('NVIDIA_MODEL', 'moonshotai/kimi-k3.1-pro') == 'moonshotai/kimi-k3.1-pro')
    else:
        cloud_ready = (choice == 'openrouter' and bool(secrets.get('OPENROUTER_API_KEY'))
                       and secrets.get('OPENROUTER_MODEL', 'z-ai/glm-5.3:free').endswith(':free'))
    pack = (DATA / 'organizer' / 'rt05-39bdaa32c5b3' / 'R5_Voice_of_Store_Engine.zip').exists()
    model = (DATA / 'competition' / 'public-baseline' / 'rt05-local-model.json').exists()
    return {
        'offline': [('Official store list and taxonomy', pack), ('Verified local model', model), ('No internet needed', True)],
        'online': [('Groq transcription key', 'GROQ_API_KEY' in secrets), ('Cloud analysis explicitly enabled', cloud_ready),
                   ('Supabase sign-in and storage', {'SUPABASE_URL', 'SUPABASE_REFRESH_TOKEN'} <= secrets),
                   ('Google Drive and Sheets', 'GOOGLE_REFRESH_TOKEN' in secrets)],
    }


def page():
    ready = readiness()
    current = backend.mode

    def card(mode, title, subtitle, items):
        rows = ''.join(f'<li class="{"ok" if ok else "no"}">{"✓" if ok else "✕"} {html.escape(name)}</li>' for name, ok in items)
        active = ' <span class="badge">Running</span>' if current == mode else ''
        return (f'<form method="post" action="/start" class="card"><input type="hidden" name="mode" value="{mode}">'
                f'<h2>{title}{active}</h2><p>{subtitle}</p><ul>{rows}</ul>'
                f'<button>{"Restart" if current == mode else "Open"} in {title}</button></form>')

    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TRUGVOX · Choose mode</title><style>
:root{{color-scheme:dark;--bg:#090d15;--panel:#111824;--line:#233044;--text:#e4ecf8;--muted:#92a1b9;--blue:#528eff}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:15px system-ui;min-height:100vh;display:grid;place-items:center;padding:24px 16px}}
main{{max-width:860px;width:100%}}h1{{font-size:30px;margin:6px 0}}small{{color:var(--muted);letter-spacing:2px}}p{{color:var(--muted)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:18px;margin-top:22px}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:22px;display:flex;flex-direction:column}}
.card h2{{margin:0 0 4px;font-size:20px}}ul{{list-style:none;padding:0;margin:12px 0 18px;flex:1}}li{{padding:4px 0;font-size:13px}}
.ok{{color:#7ee2a8}}.no{{color:#f2bf70}}button{{font:inherit;border:0;border-radius:8px;padding:12px;background:#2868df;color:#fff;cursor:pointer}}
.badge{{font-size:11px;background:#1f5132;color:#9ff0c0;border-radius:10px;padding:2px 8px;vertical-align:middle}}
#status{{margin-top:18px;color:var(--muted)}}a{{color:var(--blue)}}
</style></head><body><main><small>TRUGVOX · VOICE OF STORE</small><h1>Choose how to run TRUGVOX</h1>
<p>The same dashboard works in both modes. Offline keeps everything on this computer; Online uses your connected cloud services.</p>
<div class="grid">
{card('offline', 'Offline mode', 'SQLite, local files and the verified local model. Used for official ZENITH evaluation.', ready['offline'])}
{card('online', 'Online mode', 'Supabase, Google Drive and Sheets, Groq speech-to-text and cloud AI analysis (free OpenRouter model or NVIDIA Kimi).', ready['online'])}
</div><p id="status">{"Currently running: " + current + " mode · <a href='" + APP_URL + "/'>open dashboard</a>" if current else "No mode running yet."}</p>
</main></body></html>'''


def starting(mode):
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>TRUGVOX · Starting</title>
<style>body{{margin:0;background:#090d15;color:#e4ecf8;font:16px system-ui;display:grid;place-items:center;min-height:100vh}}p{{color:#92a1b9}}</style></head>
<body><main><h1>Starting {mode} mode…</h1><p id="s">Preparing the workspace.</p></main><script>
const want={json.dumps(mode)};
async function poll(){{try{{const r=await fetch('/status');const s=await r.json();
if(s.health&&s.health.mode===want){{location.href={json.dumps(APP_URL + '/')};return}}
document.getElementById('s').textContent=s.running?'Starting services…':'The backend stopped. Return to the mode chooser and try again.';}}catch(e){{}}
setTimeout(poll,800)}}poll();</script></body></html>'''


class Handler(BaseHTTPRequestHandler):
    def send(self, body, status=200, kind='text/html; charset=utf-8'):
        data = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/status':
            running = backend.process is not None and backend.process.poll() is None
            return self.send(json.dumps({'mode': backend.mode, 'running': running, 'health': backend.health()}), kind='application/json')
        if self.path in ('/', '/index.html'):
            return self.send(page())
        self.send('Not found', 404, 'text/plain')

    def do_POST(self):
        if self.path != '/start' or self.headers.get('Origin', LAUNCHER_URL) != LAUNCHER_URL:
            return self.send('Forbidden', 403, 'text/plain')
        length = int(self.headers.get('Content-Length', '0') or 0)
        fields = dict(part.split('=', 1) for part in self.rfile.read(min(length, 1024)).decode().split('&') if '=' in part)
        mode = fields.get('mode')
        if mode not in ('online', 'offline'):
            return self.send('Choose online or offline', 400, 'text/plain')
        backend.start(mode)
        self.send(starting(mode))

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(('127.0.0.1', LAUNCHER_PORT), Handler)
    print(f'TRUGVOX launcher running at {LAUNCHER_URL}. Close this window to stop TRUGVOX.')
    if '--no-browser' not in sys.argv:
        threading.Timer(0.5, lambda: webbrowser.open(LAUNCHER_URL)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        backend.stop()


if __name__ == '__main__':
    main()
