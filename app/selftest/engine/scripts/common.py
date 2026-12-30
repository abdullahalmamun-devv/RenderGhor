"""Shared helpers. Every command runs inside a project folder that holds brief.json."""
import json, os, sys, subprocess, shutil, threading, functools, http.server, tempfile
TMP = tempfile.gettempdir()
def note(**k):
    """one line for the render tool that watches this run"""
    if os.environ.get('PCM_JSON'): print('@@'+json.dumps(k, ensure_ascii=False), flush=True)
def swap(a, b):
    """os.replace that waits a moment: on Windows a virus scanner often still holds a new file"""
    import time
    for i in range(30):
        try: return os.replace(a, b)
        except PermissionError:
            if i == 29: raise
            time.sleep(.2)
def dump(o, p):
    """all or nothing: a power cut must not leave half a file"""
    with open(p+'.part', 'w', encoding='utf8') as f: json.dump(o, f, ensure_ascii=False)
    swap(p+'.part', p)
def live(im, w=420):
    """the picture that is being made, for the render tool's window"""
    if not os.environ.get('PCM_JSON'): return
    import cv2; os.makedirs('work', exist_ok=True)
    try: cv2.imwrite('work/live.part.jpg', cv2.resize(im, (w, round(im.shape[0]*w/im.shape[1])), interpolation=cv2.INTER_AREA), [1, 88]); os.replace('work/live.part.jpg', 'work/live.jpg')
    except OSError: pass                                     # somebody is reading it: the next one will do
SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(SKILL, 'assets', 'engine')
# px kept clear on a 1080x1920 canvas. Platforms move these: re-check for paid work. rail = like/share column (width, from y)
SAFE = {
    'meta_ads':      dict(t=269, b=672, l=65, r=65),
    'tiktok_ads':    dict(t=240, b=660, l=120, r=120),
    'youtube_ads':   dict(t=288, b=672, l=48, r=192),
    'universal_ads': dict(t=288, b=672, l=120, r=192),
    'organic':       dict(t=200, b=330, l=70, r=70),      # working value: captions and buttons sit below y=1590
    'none':          dict(t=90, b=90, l=70, r=70),
}
def die(m): sys.exit('STOP: '+m)
def brief(p='brief.json'):
    if not os.path.exists(p): die('brief.json not found. Run this inside the project folder (film.py new <folder> makes one).')
    b = json.load(open(p, encoding='utf8'))
    if not isinstance(b['size'], list): die('size is not decided yet: film.py gate lists everything that is open')
    W, H = b['size']; s = b.get('safe') or SAFE.get(b.get('platform', 'organic'))
    if s is None: die('unknown platform. Known: '+', '.join(SAFE))
    if not b.get('safe') and W >= H*.75: s = dict(t=70, b=90, l=80, r=80)          # 4:5, 1:1 and 16:9 carry no app buttons over the picture
    b['_safe'] = dict(l=s['l'], t=s['t'], r=W-s['r'], b=H-s['b']); return b
def shots(root='.'):
    """finished shots of shoot.py, with range, file type and pins"""
    import glob; o = {}
    for f in glob.glob(os.path.join(root, 'shots', '*', 'state.json')):
        s = json.load(open(f))
        if 'ext' in s: o[os.path.basename(os.path.dirname(f))] = s
    for f in glob.glob(os.path.join(root, 'work', 'looks', '*_*.png')):          # not traced yet: the page shows the nearest look, marked LOOK
        n, _, t = os.path.basename(f)[:-4].rpartition('_')
        if n not in o or 'looks' in o[n]: o.setdefault(n, dict(looks=[]))['looks'].append(t); q = os.path.join(root, 'work', 'looks', n+'.texts.json'); o[n]['texts'] = json.load(open(q)) if os.path.exists(q) else []; q = os.path.join(root, 'work', 'looks', '_pins', n, 'state.json'); os.path.exists(q) and o[n].update(json.load(open(q)))
    return o
def money(b, n):
    q = b['currency']; n = int(n) if float(n).is_integer() else round(n, 2); s = f'{n:.2f}' if isinstance(n, float) else str(n); i, _, d = s.partition('.')
    if q.get('group') == 'en-IN' and len(i) > 3:                                    # 1,25,000 style
        h, t = i[:-3], i[-3:]; g = []
        while h: g.insert(0, h[-2:]); h = h[:-2]
        i = ','.join(g+[t])
    else: i = f'{int(i):,}'
    s = i+('.'+d if d else '')
    if b.get('numerals') == 'bn': s = s.translate(str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯'))
    return s+q['symbol'] if q.get('after') else q['symbol']+s
def offer(b):
    o = b.get('offer')
    if not o: return None
    P = {p['id']: p for p in b['products']}; sep = sum(P[i]['price'] for i in o['items']); was = o.get('compare_at') or sep
    return dict(separate=sep, was=was, price=o['price'], save=was-o['price'], pct=round((was-o['price'])/was*100))
def chrome():
    if os.path.exists(os.environ.get('PCM_CHROME', '')): return os.environ['PCM_CHROME']
    for n in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'):
        if shutil.which(n): return shutil.which(n)
    return None                                            # Playwright then uses its own bundled browser
class _H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def end_headers(self): self.send_header('Cache-Control', 'no-store'); super().end_headers()
    def do_GET(self):
        if self.path.split('?')[0] == '/brief.js':
            d = ('window.BRIEF='+json.dumps(brief(os.path.join(self.directory, 'brief.json')), ensure_ascii=False)+';window.SHOTS='+json.dumps(shots(self.directory))+';').encode(); self.send_response(200); self.send_header('Content-Type', 'text/javascript; charset=utf-8'); self.send_header('Content-Length', str(len(d))); self.end_headers(); self.wfile.write(d); return
        if self.path.split('?')[0] == '/fonts.css': self.path = '/web/vendor/fonts/fonts.css'
        super().do_GET()
_H.extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, '.js': 'text/javascript', '.woff2': 'font/woff2', '.glb': 'model/gltf-binary'}
def serve(root='.'):
    """its own server on a free port, alive as long as this process: background servers get killed between turns"""
    s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(_H, directory=os.path.abspath(root))); threading.Thread(target=s.serve_forever, daemon=True).start(); return f'http://127.0.0.1:{s.server_port}'
class Page:
    def __init__(s, variant=None, root='.', spy=''):
        from playwright.sync_api import sync_playwright
        s.p = sync_playwright().start(); s.b = s.p.chromium.launch(executable_path=chrome(), args=['--use-angle=swiftshader', '--use-gl=angle', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--no-sandbox', '--hide-scrollbars', '--disable-lcd-text', '--force-color-profile=srgb', '--disable-accelerated-2d-canvas'])
        W, H = brief()['size']; s.g = s.b.new_page(viewport=dict(width=W, height=H)); s.g.set_default_timeout(300000); s.err = []
        s.g.on('pageerror', lambda e: s.err.append(str(getattr(e, 'stack', '') or e)[:600])); s.g.on('console', lambda m: s.err.append(m.text) if m.type == 'error' and 'Failed to load' not in m.text else None); s.g.on('response', lambda r: s.err.append(f'{r.status} {r.url}') if r.status >= 400 and 'favicon' not in r.url else None)
        s.g.add_init_script(f'window.VARIANT={json.dumps(variant)};'+spy); s.g.goto(serve(root)+'/web/film.html')
        try: s.g.wait_for_function('window.ready', timeout=30000); s.g.evaluate('()=>window.ready')
        except Exception as e: s.close(); die('the page did not start.\n'+'\n'.join(s.err or [str(e)]))
        s.meta = s.g.evaluate('()=>meta()')
    def frame(s, t, kind='jpeg', q=.94):
        """t in seconds -> image bytes"""
        import base64; return base64.b64decode(s.g.evaluate("async([f,k,q])=>{await render(f);return document.getElementById('c').toDataURL('image/'+k,q)}", [round(t*s.meta['fps']), kind, q]).split(',')[1])
    def close(s):
        try: s.b.close(); s.p.stop()
        except Exception: pass
def cv(b):
    import cv2, numpy as np; return cv2.imdecode(np.frombuffer(b, np.uint8), 1)
def probe(path):
    if not shutil.which('ffprobe'):                         # some ffmpeg packages come without it
        import re, cv2; t = subprocess.run(['ffmpeg', '-hide_banner', '-i', path, '-map', '0:a?', '-f', 'null', '-'], capture_output=True, text=True, encoding='utf8', errors='replace').stderr; c = cv2.VideoCapture(path); fps = c.get(5); n = 0
        while c.grab(): n += 1
        d = [int(h)*3600+int(m)*60+float(s) for h, m, s in re.findall(r'time=(\d+):(\d+):([\d.]+)', t)]; q = re.search(r'Video: (\w+).*?(yuv\w+)', t)
        return dict(codec_type='video', width=int(c.get(3)), height=int(c.get(4)), nb_frames=str(n), duration=str(n/max(fps, 1)), r_frame_rate=f'{fps:.0f}/1', codec_name=q.group(1) if q else '?', pix_fmt=q.group(2) if q else '?'), dict(codec_type='audio', duration=str(d[-1])) if 'Audio:' in t and d else None, {}
    j = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path], capture_output=True, text=True, check=True).stdout)
    return next((s for s in j['streams'] if s['codec_type'] == 'video'), None), next((s for s in j['streams'] if s['codec_type'] == 'audio'), None), j['format']
