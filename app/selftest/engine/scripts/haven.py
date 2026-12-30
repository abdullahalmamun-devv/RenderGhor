"""Real scanned things, real light, real surfaces: Poly Haven, CC0 (free for ads, no credit needed). Everything is cached in ~/.cache/polyhaven.
python3 haven.py find models|hdris|textures word [word...]      python3 haven.py sheet models id id ...  (preview pictures)"""
import json, os, signal, sys, urllib.request, concurrent.futures as cf
C = os.path.abspath('haven') if os.path.isdir('haven') else os.path.expanduser('~/.cache/polyhaven');        # a project packed for another machine carries its own
USED = set(); UA = {'User-Agent': 'product-commercial-motion-skill'}
def get(u, p=None):
    p and USED.add(p)
    if p and os.path.exists(p): return p
    d = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=120).read()
    if not p: return d
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p+'.part', 'wb').write(d); from common import swap; swap(p+'.part', p); return p
def index(t):
    p = f'{C}/{t}.json'; return json.load(open(get('https://api.polyhaven.com/assets?t='+t, p)))
def files(i): return json.load(open(get('https://api.polyhaven.com/files/'+i, f'{C}/files/{i}.json')))
def hdri(i, res='2k'): f = files(i)['hdri']; res = res if res in f else sorted(f)[0]; return get(f[res]['hdr' if 'hdr' in f[res] else 'exr']['url'], f'{C}/hdri/{i}_{res}.'+('hdr' if 'hdr' in f[res] else 'exr'))
def model(i, res='2k'):
    f = files(i)['gltf']; res = res if res in f else sorted(f)[0]; g = f[res]['gltf']; d = f'{C}/model/{i}_{res}'; p = get(g['url'], f'{d}/{i}.gltf')
    with cf.ThreadPoolExecutor(6) as x: list(x.map(lambda kv: get(kv[1]['url'], f'{d}/{kv[0]}'), g['include'].items()))
    return p
def texture(i, res='2k'):
    f = files(i); o = {}
    for k, n in (('Diffuse', 'color'), ('nor_gl', 'normal'), ('Rough', 'rough'), ('Displacement', 'height'), ('AO', 'ao')):
        if k in f: q = f[k].get(res) or f[k][sorted(f[k])[0]]; e = 'jpg' if 'jpg' in q else 'png' if 'png' in q else 'exr'; o[n] = get(q[e]['url'], f'{C}/texture/{i}_{res}/{n}.{e}')
    return o
def find(t, ws):
    m = index(t); r = []
    for k, v in m.items():
        s = ' '.join([k, v.get('name', '')]+v.get('tags', [])+v.get('categories', [])).lower(); n = sum(w.lower() in s for w in ws)
        if n: r.append((n, v.get('download_count', 0), k, ', '.join(v.get('tags', [])[:7])))
    return sorted(r, reverse=True)
if __name__ == '__main__':
    hasattr(signal, 'SIGPIPE') and signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    if len(sys.argv) > 3 and sys.argv[1] == 'find':
        for n, _, k, g in find(sys.argv[2], sys.argv[3:])[:30]: print(f'{k:34}{g}')
    elif len(sys.argv) > 3 and sys.argv[1] == 'sheet':
        import cv2, numpy as np; R = []
        for i in sys.argv[3:]:
            q = cv2.imdecode(np.frombuffer(get(f'https://cdn.polyhaven.com/asset_img/thumbs/{i}.png?width=300&height=300'), np.uint8), 1)
            if q is None: continue
            b = np.full((300, 300, 3), 60, np.uint8); s = 300/max(q.shape[:2]); q = cv2.resize(q, None, fx=s, fy=s)[:300, :300]; b[:q.shape[0], :q.shape[1]] = q; cv2.putText(b, i[:34], (6, 292), 0, .42, (255, 255, 255), 1, cv2.LINE_AA); R.append(b)
        while len(R) % 6: R.append(np.zeros_like(R[0]))
        os.makedirs('qa', exist_ok=True); cv2.imwrite('qa/haven.jpg', np.vstack([np.hstack(R[i:i+6]) for i in range(0, len(R), 6)])); print('qa/haven.jpg')
    else: print(__doc__)
