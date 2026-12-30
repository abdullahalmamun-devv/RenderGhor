"""Uses the real app like a person would: prepares the engine, opens a project ZIP, renders it and checks the film.
python test/drive.py <app> <project.zip> [quality]"""
import json, os, subprocess, sys, time, urllib.request, urllib.error
app, zip_, q = sys.argv[1], sys.argv[2], (sys.argv[3:] or ['preview'])[0]
home = os.path.expanduser('~'); root = os.path.join(os.environ['LOCALAPPDATA'], 'RenderGhor') if os.name == 'nt' else os.path.join(home, 'Library/Application Support/RenderGhor') if sys.platform == 'darwin' else os.path.join(home, '.local/share/RenderGhor')
if len(root) > 70 and os.name == 'nt': root = 'C:\\RenderGhor'
P = subprocess.Popen([app, '--no-window']); f = os.path.join(root, 'running.json')
for _ in range(60):
    if os.path.exists(f): break
    time.sleep(.5)
time.sleep(1); R = json.load(open(f))
def api(p, b=None, raw=None):
    r = urllib.request.Request(f"http://{R['host']}/api/{p}", data=raw if raw is not None else json.dumps(b).encode() if b is not None else None, headers={'X-Key': R['key'], 'X-Name': 'test.zip'})
    try: return json.load(urllib.request.urlopen(r, timeout=180))
    except urllib.error.HTTPError as e: return json.load(e)
def fail(m): print('FAILED:', m); print('\n'.join(api('state')['log'] or [])); P.kill(); sys.exit(1)
sys.stdout.reconfigure(encoding='utf8'); t = time.time(); print('setup', api('setup', {})); last = ''
while 1:
    time.sleep(3); s = api('state')['setup']; k = f"step {s['step']} {s['text']}"
    if k != last: print(f'{time.time()-t:5.0f} s', k, flush=True); last = k
    if not s['running']: break
if not s['ready']: fail(s['error'])
print('device', s['device']); u = api('upload', raw=open(zip_, 'rb').read()); 'id' in u or fail(u); i = u['id']; run = lambda: next(j for j in api('state')['jobs'] if j['id'] == i)['runs'].get(q) or {}
print('render', api('render', {'id': i, 'q': q})); time.sleep(40); api('stop', {}); time.sleep(4); print('stopped at', run().get('pct')); print('go on', api('render', {'id': i, 'q': q})); n = 0
while 1:
    time.sleep(5); r = run(); n += 1
    if n % 6 == 0: print(f"{time.time()-t:5.0f} s  {r['pct']*100:.0f}% {r['stage']}", flush=True)
    if r['status'] != 'running': break
if r['status'] != 'done' or r.get('problems'): fail(r)
print('film', r['file'], os.path.getsize(r['file']), 'bytes,', r['sec'], 's'); os.makedirs('result', exist_ok=True); import shutil; shutil.copy(r['file'], 'result/film.mp4'); P.kill()
