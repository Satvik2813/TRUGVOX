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


MODES = {'model1': 'Offline · Model 1 (ZENITH rules)', 'model2': 'Offline · Model 2 (all Indian languages)', 'online': 'Online (API)'}
MODELS = DATA / 'models'
# Pinned offline models (code tree SHA-256; Model 2 classifier trained locally from that code).
PINS = {'TRUGVOX_MODEL1_CODE_SHA256': 'fe35eea5d35965c3da4cf1bddd8129b913153f26e875def0dcbc237199781b85',
        'TRUGVOX_MODEL2_CODE_SHA256': 'be4069d6f6c884fab4045ce08611249738aea545c1005d915b3db3d539ff985d',
        'TRUGVOX_MODEL2_SHA256': 'd2fdb7da061e0772fc83f20ca0769056bf3bd36d8dbe739fe4826ae0912967d0'}
LAST = DATA / 'launcher.json'


def last_mode():
    try:
        mode = json.loads(LAST.read_text(encoding='utf-8')).get('mode')
        return mode if mode in MODES else None
    except (OSError, ValueError):
        return None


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
        env = {k: v for k, v in os.environ.items() if not k.startswith(ONLINE_ONLY) and not k.startswith('TRUGVOX_OFFLINE_MODEL')}
        env.update(TRUGVOX_PORT=str(APP_PORT), TRUGVOX_LAUNCHER_URL=LAUNCHER_URL)
        if mode in ('model1', 'model2'):
            env.update(TRUGVOX_OFFLINE_MODEL=mode, TRUGVOX_MODELS_DIR=str(MODELS), **PINS)
        try:
            LAST.write_text(json.dumps({'mode': mode}), encoding='utf-8')
        except OSError:
            pass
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
    if choice in ('api', 'hybrid'):
        cloud_ready = ((bool(secrets.get('NVIDIA_API_KEY')) and secrets.get('NVIDIA_FREE_QUOTA_CONFIRMED') == '1')
                       or (bool(secrets.get('OPENROUTER_API_KEY')) and secrets.get('OPENROUTER_MODEL', 'x:free').endswith(':free')))
    elif choice == 'nvidia':
        cloud_ready = (bool(secrets.get('NVIDIA_API_KEY')) and secrets.get('NVIDIA_FREE_QUOTA_CONFIRMED') == '1'
                       and secrets.get('NVIDIA_MODEL', 'moonshotai/kimi-k3.1-pro') == 'moonshotai/kimi-k3.1-pro')
    else:
        cloud_ready = (choice == 'openrouter' and bool(secrets.get('OPENROUTER_API_KEY'))
                       and secrets.get('OPENROUTER_MODEL', 'z-ai/glm-5.3:free').endswith(':free'))
    pack = (DATA / 'organizer' / 'rt05-39bdaa32c5b3' / 'R5_Voice_of_Store_Engine.zip').exists()
    model = (DATA / 'competition' / 'public-baseline' / 'rt05-local-model.json').exists()
    model1 = (MODELS / 'model1' / 'FULL_CODE' / 'r5lib.py').exists()
    model2 = (MODELS / 'model2' / 'models' / 'model2.pkl').exists()
    translator = (MODELS / 'model2' / 'models' / 'bodhan-Q4_K_M.gguf').exists()
    return {
        'model1': [('Official store list, labels and taxonomy', pack), ('Model 1 engine (pinned)', model1),
                   ('English, Hinglish, Tamil, Marathi (RT-05 rules)', True), ('No internet needed', True)],
        'model2': [('Official store list, labels and taxonomy', pack), ('Model 2 engine (pinned, trained locally)', model2),
                   ('Romanized and native-script Indian languages', True),
                   ('English translation: ' + ('on' if translator else 'off (word map only)'), translator), ('No internet needed', True)],
        'online': [('Groq transcription key', 'GROQ_API_KEY' in secrets), ('AI analysis: NVIDIA Kimi first, then OpenRouter (free)', cloud_ready),
                   ('Supabase sign-in and storage', {'SUPABASE_URL', 'SUPABASE_REFRESH_TOKEN'} <= secrets.keys()),
                   ('Google Drive and Sheets', 'GOOGLE_REFRESH_TOKEN' in secrets)],
    }


def page():
    ready = readiness()
    current = backend.mode
    remembered = last_mode()

    def card(mode, title, subtitle, items):
        rows = ''.join(f'<li class="{"ok" if ok else "no"}">{"✓" if ok else "✕"} {html.escape(name)}</li>' for name, ok in items)
        active = (' <span class="badge">Running</span>' if current == mode
                  else ' <span class="badge last">Last used</span>' if remembered == mode and not current else '')
        return (f'<form method="post" action="/start" class="card"><input type="hidden" name="mode" value="{mode}">'
                f'<h2>{title}{active}</h2><p>{subtitle}</p><ul>{rows}</ul>'
                f'<button>{"Restart" if current == mode else "Open"} in {title}</button></form>')

    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TRUGVOX · Choose mode</title><link rel="icon" href="/brand/icon.png"><style>
:root{{color-scheme:light;--bg:#f6f1e8;--panel:#fffefa;--line:#e5ded3;--text:#081a36;--muted:#526179;--blue:#a44808}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:15px system-ui;min-height:100vh;display:grid;place-items:center;padding:24px 16px}}
main{{max-width:1000px;width:100%}}h1{{font-size:clamp(30px,6vw,48px);letter-spacing:-.045em;margin:6px 0}}p{{color:var(--muted)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:18px;margin-top:22px}}
.card{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:22px;display:flex;flex-direction:column}}
.card h2{{margin:0 0 4px;font-size:20px}}ul{{list-style:none;padding:0;margin:12px 0 18px;flex:1}}li{{padding:4px 0;font-size:13px}}
.ok{{color:#17624c}}.no{{color:#93420e}}button{{font:inherit;border-radius:8px;padding:12px;cursor:pointer}}
.badge{{font-size:11px;background:#dbf2e7;color:#14543a;border-radius:10px;padding:2px 8px;vertical-align:middle}}.badge.last{{background:#f7e8d8;color:#7c3710}}
#status{{margin-top:18px;color:var(--muted)}}a{{color:var(--blue)}}
</style><link rel="stylesheet" href="/brand.css"></head><body class="trugvox-launcher"><main>
<div class="launcher-masthead"><img class="launcher-brand" src="/brand/wordmark.png" alt="TRUGVOX" width="748" height="154">
<h1>Choose an execution mode</h1><p>Offline modes keep processing on this computer. Online uses your configured cloud services.</p></div>
<div class="grid">
{card('model1', MODES['model1'], 'The hackathon engine: follows the RT-05 rules and its four language varieties. Use for the official ZENITH evaluation.', ready['model1'])}
{card('model2', MODES['model2'], 'Our broader engine: reads romanized and native-script Indian languages, including South Indian ones. No competition rules.', ready['model2'])}
{card('online', MODES['online'], 'Supabase, Google Drive and Sheets, Groq speech-to-text, and AI analysis by NVIDIA Kimi first, then OpenRouter Nemotron (free).', ready['online'])}
</div><p id="status">{"Currently running: " + MODES.get(current, current) + " · <a href='" + APP_URL + "/'>open dashboard</a>" if current else "No mode running yet."}</p>
</main></body></html>'''


def starting(mode):
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TRUGVOX · Starting</title>
<link rel="icon" href="/brand/icon.png"><style>body{{margin:0;display:grid;place-items:center;min-height:100vh;padding:16px;box-sizing:border-box}}</style><link rel="stylesheet" href="/brand.css"></head>
<body class="trugvox-launcher"><main class="launcher-masthead"><img class="launcher-brand" src="/brand/wordmark.png" alt="TRUGVOX" width="748" height="154">
<h1>Starting {html.escape(MODES.get(mode, mode))}…</h1><p id="s" role="status">Preparing the workspace.</p></main><script>
const want={json.dumps('online' if mode == 'online' else 'offline')};
async function poll(){{try{{const r=await fetch('/status');const s=await r.json();
if(s.health&&s.health.mode===want){{location.href={json.dumps(APP_URL + '/')};return}}
document.getElementById('s').textContent=s.running?'Starting services…':'The backend stopped. Return to the mode chooser and try again.';}}catch(e){{}}
setTimeout(poll,800)}}poll();</script></body></html>'''


class Handler(BaseHTTPRequestHandler):
    def send(self, body, status=200, kind='text/html; charset=utf-8'):
        data = body.encode('utf-8') if isinstance(body, str) else body
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        assets = {
            '/brand.css': ('brand.css', 'text/css; charset=utf-8'),
            '/brand/icon.png': ('brand/icon.png', 'image/png'),
            '/brand/wordmark.png': ('brand/wordmark.png', 'image/png'),
        }
        if self.path in assets:
            path, kind = assets[self.path]
            return self.send((ROOT / 'web' / path).read_bytes(), kind=kind)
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
        if mode == 'offline':
            mode = 'model1'
        if mode not in MODES:
            return self.send('Choose Model 1, Model 2 or Online', 400, 'text/plain')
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
