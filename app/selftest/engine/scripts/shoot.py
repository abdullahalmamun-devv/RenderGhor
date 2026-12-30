"""Renders the shots in shots/*.py with studio.py.
python3 shoot.py still  shots/x.py 1.2 2.0 [--spp 24 --scale .4]   quick looks, joined in one sheet: work/looks/x.jpg
python3 shoot.py block  shots/x.py                                 the movement only: tiny, every second frame, much faster: work/looks/x_block.mp4
python3 shoot.py shoot  shots/x.py [shots/y.py ...]                final frames: shots/x/f00001.jpg (or .webp with alpha)
SHOT = dict(a=start s, b=end s in the film, mode='warp'|'full', keys=8 (frames a second that are ray traced in warp mode), spp=10, scale=.67, fps=30, shutter=.5)
warp: every key is ray traced, the frames between are built from the exact 3D movement of each pixel. For everything that moves without changing shape or colour.
full: every frame ray traced, real motion blur. For liquids, cloth, things that appear, change or are seen moving through glass.
  region=(x0,y0,x1,y1) as shares of the picture, y down: with a locked camera only this part is traced again, the rest stays the first frame.
pins=lambda S: {'cap': (S.b, (0,0,15.4))}: points whose screen position the 2D page can follow (type that sticks to the object)."""
import sys, os, json, time, hashlib, importlib.util, argparse, glob, subprocess
import numpy as np, cv2
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, H)
from common import note, live, swap, dump, TMP
def setting(d):
    """quality chosen on the machine that renders: PCM_QUALITY preview | full | best"""
    q = os.environ.get('PCM_QUALITY', 'full')
    if q == 'preview': return max(4, d['spp']//2), min(d['scale'], .34)
    if q == 'best': return d['spp']*3, 1.
    return d['spp'], d['scale']
def conf(p):
    s = importlib.util.spec_from_file_location('shot', p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); d = dict(a=0, b=1, mode='warp', keys=8, spp=10, scale=.67, fps=30, shutter=.5, size=None, pins=None, region=None); br = 'brief.json'
    if os.path.exists(br): d['fps'] = json.load(open(br)).get('fps', 30)
    d.update(m.SHOT)
    if not d['size']: q = json.load(open(br)).get('size') if os.path.exists(br) else 0; d['size'] = tuple(q) if isinstance(q, list) else (1080, 1920)
    return m, d
KEYS = ('location', 'rotation_euler', 'rotation_quaternion', 'scale')
def state(bpy):
    """everything that a pose can move"""
    o = {}
    for x in bpy.data.objects:
        for k in KEYS:
            if k.startswith('rotation') and (k == 'rotation_euler') == (x.rotation_mode == 'QUATERNION'): continue
            o[('o', x.name, k)] = tuple(getattr(x, k))
        if x.type == 'CAMERA': o[('c', x.data.name, 'lens')] = x.data.lens; o[('d', x.data.name, 'focus_distance')] = x.data.dof.focus_distance; o[('d', x.data.name, 'aperture_fstop')] = x.data.dof.aperture_fstop
        if x.type == 'LIGHT': o[('l', x.data.name, 'energy')] = x.data.energy
    return o
def owner(bpy, k): return {'o': lambda n: bpy.data.objects[n], 'c': lambda n: bpy.data.cameras[n], 'd': lambda n: bpy.data.cameras[n].dof, 'l': lambda n: bpy.data.lights[n]}[k[0]](k[1])
def bake(bpy, m, S, T):
    A = []; last = {}
    for t in T:
        m.pose(S, t); st = state(bpy)
        for k, v in st.items():                                    # quaternions: never the long way round
            if k[2] == 'rotation_quaternion' and k in last and sum(a*b for a, b in zip(v, last[k])) < 0: st[k] = tuple(-a for a in v)
        last = st; A.append(st)
    moving = [k for k in A[0] if any(a.get(k) != A[0][k] for a in A)]
    for i, a in enumerate(A):
        for k in moving: o = owner(bpy, k); setattr(o, k[2], a[k]); o.keyframe_insert(k[2], frame=i)
    for ac in bpy.data.actions:
        for cv in fcurves(ac):
            for p in cv.keyframe_points: p.interpolation = 'LINEAR'
    return moving
def fcurves(ac):
    if hasattr(ac, 'fcurves'): return list(ac.fcurves)
    return [c for l in ac.layers for s in l.strips for b in s.channelbags for c in b.fcurves]
def stage(p, spp=None, scale=None, draft=False):
    import bpy, studio
    m, d = conf(p); S = studio.Studio(d['size']); m.build(S); a, b = setting(d); S.quality(spp or a, scale or b, d.get('bounces', 8), .05 if draft else d.get('noise', .02)); return bpy, m, S, d
class turn:
    """one trace at a time on this machine; between two keys a quick look from another process may slip in"""
    def __enter__(s):
        s.f = open(os.path.join(TMP, 'shoot.lock'), 'w')
        try: import fcntl
        except ImportError: return                           # Windows
        try: fcntl.flock(s.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: t = time.time(); fcntl.flock(s.f, fcntl.LOCK_EX); time.time()-t > 60 and print('waited for another trace', flush=True)
    def __exit__(s, *a): s.f.close(); time.sleep(.15)
def render(bpy, png, exr=None):
    global SPENT
    with turn(): t = time.time(); _render(bpy, png, exr); SPENT = time.time()-t
SPENT = 0
def _render(bpy, png, exr=None):
    r = bpy.context.scene.render; bpy.ops.render.render(write_still=False); im = bpy.data.images['Render Result']; f = r.image_settings
    if hasattr(f, 'media_type'): f.media_type = 'IMAGE'
    f.file_format = 'PNG'; f.color_mode = 'RGBA' if r.film_transparent else 'RGB'; f.color_depth = '16'; f.compression = 5; im.save_render(png)
    if exr:
        if hasattr(f, 'media_type'): f.media_type = 'MULTI_LAYER_IMAGE'
        f.file_format = 'OPEN_EXR_MULTILAYER'; f.color_depth = '32'; f.exr_codec = 'ZIP'; im.save_render(exr)
def quiet(fn, *a):                                                  # Blender talks a lot
    fd = os.dup(1); n = os.open(os.devnull, os.O_WRONLY); sys.stdout.flush(); os.dup2(n, 1)
    try: return fn(*a)
    finally: sys.stdout.flush(); os.dup2(fd, 1); os.close(fd); os.close(n)
def passes(exr):
    import OpenEXR
    c = {}; [c.update(q.channels) for q in OpenEXR.File(exr, separate_channels=True).parts]; g = lambda s: next(v.pixels for k, v in c.items() if k.endswith(s)); v = np.stack([g('Vector.'+q) for q in 'XYZW'], -1).astype(np.float32); return v, g('Depth.'+('V' if any(k.endswith('Depth.V') for k in c) else 'Z')).astype(np.float32)
# ---------------------------------------------------------------- frames between the keys
def curve(v, u):
    """how far each pixel has gone at u (0 this key, 1 next key, -1 key before): a parabola through the three, so speed never jumps"""
    p, n = v[..., :2], v[..., 2:]; return u*(n-p)*.5+u*u*(n+p)*.5
class Key:
    def __init__(s, png, npz, first, last, size):
        im = cv2.imread(png, cv2.IMREAD_UNCHANGED).astype(np.float32)/65535; s.a = im.shape[2] == 4; q = np.load(npz); v, z = q['v'].astype(np.float32), q['z'].astype(np.float32); h, w = im.shape[:2]; W, H_ = size
        if s.a: im[..., :3] = im[..., :3]**2.2*im[..., 3:]
        else: im = im**2.2
        s.im = np.maximum(0, cv2.resize(im, size, interpolation=cv2.INTER_LANCZOS4)) if (w, h) != size else im; v = np.nan_to_num(v)*np.array([W/w, -H_/h, -W/w, H_/h], np.float32)*.5       # px on the half-size map; before = (x, -y), after = (-x, y)
        if first: v[..., :2] = -v[..., 2:]
        if last: v[..., 2:] = -v[..., :2]
        hs = (W//2, H_//2); s.z = cv2.resize(z, hs, interpolation=cv2.INTER_NEAREST); s.v = cv2.resize(v, hs, interpolation=cv2.INTER_NEAREST); e = cv2.erode(s.z, np.ones((3, 3))); edge = e < s.z*.97
        v0 = s.v.copy()
        if edge.any():                                               # the soft rim of a near thing travels with it
            for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)): dz = np.roll(s.z, (dy, dx), (0, 1)); c = edge & (np.abs(dz-e) <= 1e-3*e); s.v[c] = np.roll(v0, (dy, dx), (0, 1))[c]
            s.z = np.where(edge, e, s.z)
        s.vn = s.v
        if (cv2.erode(s.z, np.ones((13, 13))) < s.z*.93).any():      # beside a near edge the movement of the near thing is a second guess
            d, vd = s.z[::4, ::4].copy(), s.v[::4, ::4].copy()
            for _ in range(6):
                bd, bv = d.copy(), vd.copy()
                for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)): dd, dv = np.roll(d, (dy, dx), (0, 1)), np.roll(vd, (dy, dx), (0, 1)); c = dd < bd*.97; bd = np.where(c, dd, bd); bv = np.where(c[..., None], dv, bv)
                d, vd = bd, bv
            s.vn = cv2.resize(vd, hs, interpolation=cv2.INTER_LINEAR)
    def solve(s, u, gx, gy):
        """where each pixel of the picture at time u came from in this key: movement, error, depth (half-size maps)"""
        F = curve(s.v, u); best = None; R = lambda m, fx, fy, i: cv2.remap(m, gx-fx, gy-fy, i, borderMode=cv2.BORDER_REPLICATE)
        for g0 in ([F, curve(s.vn, u)] if s.vn is not s.v else [F]):
            fx, fy = g0[..., 0], g0[..., 1]
            for _ in range(4): f = R(F, fx, fy, cv2.INTER_LINEAR); px, py = fx, fy; fx, fy = f[..., 0], f[..., 1]
            e = np.hypot(fx-px, fy-py)*2; z = R(s.z, fx, fy, cv2.INTER_NEAREST)
            if best is None: best = [fx, fy, e, z]
            else: c = (e < 1.) & ((best[2] > 1.) | (z < best[3]*.97)); best = [np.where(c, n, o) for n, o in zip((fx, fy, e, z), best)]
        fx, fy, e, z = [np.asarray(q, np.float32) for q in best]
        for _ in range(2): fx, fy, z = [cv2.medianBlur(q, 5) for q in (fx, fy, z)]      # no saw-teeth on moving outlines
        h, w = gx.shape; mx, my = gx-fx, gy-fy; return fx, fy, e+np.maximum(0, np.maximum(np.maximum(-mx, mx-w+1), np.maximum(-my, my-h+1)))*4, z
def full_(m, size): return cv2.resize(m, size, interpolation=cv2.INTER_LINEAR)
def between(A, B, u, g):
    """the picture at u between two keys, and the speed of every pixel there (px of the full picture per key step)"""
    GX, GY, gx, gy = g; size = GX.shape[::-1]
    fa, ga, ea, za = A.solve(u, gx, gy); fb, gb, eb, zb = B.solve(u-1, gx, gy); wa, wb = np.exp(-np.minimum(ea, 12)**2/2)+1e-4, np.exp(-np.minimum(eb, 12)**2/2)+1e-4; far = np.minimum(za, zb)*.04+.01     # what lies in front wins; what one key cannot see comes from the other
    ka, kb = np.where((za > zb+far) & (eb < 1.5), .02, 1.), np.where((zb > za+far) & (ea < 1.5), .02, 1.); q = u*u*(3-2*u); wa, wb = wa*ka*(1-q), wb*kb*q; k = cv2.GaussianBlur((wb/(wa+wb+1e-9)).astype(np.float32), (0, 0), .7)
    R = lambda im, fx, fy: cv2.remap(im, GX-full_(fx, size)*2, GY-full_(fy, size)*2, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    im = A.im if u < 1e-4 else B.im if u > 1-1e-4 else (lambda k_: R(A.im, fa, ga)*(1-k_)+R(B.im, fb, gb)*k_)(full_(k, size)[..., None])
    sp = lambda K, fx, fy, w: cv2.remap((K.v[..., 2:]-K.v[..., :2])*.5+(K.v[..., 2:]+K.v[..., :2])*w, gx-fx, gy-fy, cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE); return np.maximum(im, 0), (sp(A, fa, ga, u)*(1-k[..., None])+sp(B, fb, gb, u-1)*k[..., None])*2
def shutter(im, v, open_, g):
    """motion blur along the true path of each pixel; v px per output frame"""
    GX, GY = g[:2]; size = GX.shape[::-1]; v = v*open_; n = np.hypot(v[..., 0], v[..., 1]); px = float(np.percentile(n[::4, ::4], 99.5))
    if px < .7: return im
    s = v[::8, ::8].copy(); m = n[::8, ::8].copy()                    # a fast thing also blurs over its neighbours
    for _ in range(max(1, int(np.ceil(px/2/16)))):
        bm, bv = m.copy(), s.copy()
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)): dm, dv = np.roll(m, (dy, dx), (0, 1)), np.roll(s, (dy, dx), (0, 1)); c = dm > bm*1.15; bm = np.where(c, dm, bm); bv = np.where(c[..., None], dv, bv)
        m, s = bm, bv
    big = cv2.resize(s, v.shape[1::-1], interpolation=cv2.INTER_LINEAR); c = (np.hypot(big[..., 0], big[..., 1]) > n*1.15+1).astype(np.float32)[..., None]; F = full_(cv2.GaussianBlur(v*(1-c)+big*c, (0, 0), 1.5), size); N = int(np.clip(np.ceil(px/1.5), 3, 25)); out = 0
    for i in range(N): k = (i+.5)/N-.5; out = out+cv2.remap(im, GX-F[..., 0]*k, GY-F[..., 1]*k, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return out/N
def finish(im, out, alpha):
    im = np.clip(im, 0, None)
    if alpha: a = np.clip(im[..., 3:], 0, 1); c = np.clip((im[..., :3]/np.maximum(a, 1e-4)), 0, 1)**(1/2.2); cv2.imwrite(out, (np.concatenate([c, a], -1)*255+.5).astype(np.uint8), [cv2.IMWRITE_WEBP_QUALITY, 94]); return
    cv2.imwrite(out, (np.clip(im**(1/2.2)*255+RNG.random(im.shape[:2])[..., None], 0, 255)).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 95])
RNG = np.random.default_rng(3)
def patch(base, png, reg):
    b = cv2.imread(base, cv2.IMREAD_UNCHANGED).astype(np.float32); p = cv2.imread(png, cv2.IMREAD_UNCHANGED).astype(np.float32); h, w = b.shape[:2]; x, y = round(reg[0]*w), round(reg[1]*h); x, y = min(x, w-p.shape[1]), min(y, h-p.shape[0]); k = np.ones(p.shape[:2], np.float32); f = 14
    for s in range(f):                                              # the seam is feathered where it does not touch the picture's edge
        v = (s+.5)/f
        if y > 0: k[s] = np.minimum(k[s], v)
        if y+p.shape[0] < h: k[-1-s] = np.minimum(k[-1-s], v)
        if x > 0: k[:, s] = np.minimum(k[:, s], v)
        if x+p.shape[1] < w: k[:, -1-s] = np.minimum(k[:, -1-s], v)
    q = b[y:y+p.shape[0], x:x+p.shape[1]]; q[:] = q*(1-k[..., None])+p*k[..., None]; cv2.imwrite(png, b.clip(0, 65535).astype(np.uint16))
def pins(bpy, m, S, d, D, n0, n1):
    from bpy_extras.object_utils import world_to_camera_view as w2c; from mathutils import Vector; import math
    P = d['pins'](S); O = {k: [] for k in P}; sc = bpy.context.scene; A = {o: (o.animation_data.action if o.animation_data else None) for o in bpy.data.objects}
    for n in range(n0, n1):
        for o, a in A.items():
            if a: o.animation_data.action = None
        m.pose(S, n/d['fps']); bpy.context.view_layer.update()
        for k, (o, q) in P.items(): w = o.matrix_world@Vector(q) if o else Vector(q); c = w2c(sc, S.c, w); O[k].append([round(c.x, 5), round(1-c.y, 5), round(S.c.data.lens/36/max(c.z, .01)*(1 if d['size'][1] >= d['size'][0] else d['size'][0]/d['size'][1]), 6), int(c.z > 0 and 0 <= c.x <= 1 and 0 <= c.y <= 1)])
    for o, a in A.items():
        if a: o.animation_data.action = a
    dump(O, D+'/pins.json')
def used(p, seen=None):
    """the shot file and every module of the project it imports"""
    import re; seen = seen if seen is not None else []; seen.append(p)
    for w in re.findall(r'^\s*(?:from|import)\s+(\w+)', open(p).read(), re.M):
        for d in (os.path.dirname(p) or '.', '.'):
            q = os.path.join(d, w+'.py')
            if os.path.exists(q) and not any(os.path.samefile(q, x) for x in seen): used(q, seen)
    return seen
def spare(p): e = [os.environ.get(k, '') for k in ('PCM_QUALITY', 'PCM_DEVICE')]; return hashlib.md5(b''.join(open(f, 'rb').read() for f in used(p)+[H+'/studio.py'])+(':'.join(e).encode() if any(e) else b'')).hexdigest()[:10]
def twin(a, b):
    try: os.link(a, b)
    except OSError: import shutil; shutil.copy(a, b)
def shoot(p):
    m, d = conf(p); name = os.path.splitext(os.path.basename(p))[0]; D = os.path.join(os.path.dirname(p) or '.', name); K = D+'/keys'; os.makedirs(K, exist_ok=True); h = spare(p); st = D+'/state.json'; old = read(st)
    if old.get('hash') != h: [os.remove(f) for f in glob.glob(K+'/*')+glob.glob(D+'/f*.*')]; dump(dict(hash=h), st)
    n0, n1 = round(d['a']*d['fps']), round(d['b']*d['fps']); full = d['mode'] == 'full'; t0 = time.time()
    if old.get('hash') == h and 'ext' in old and all(os.path.exists(f"{D}/f{n:05d}.{old['ext']}") for n in range(n0, n1)): print(f'{name}: finished earlier'); return
    if full: T = [n/d['fps'] for n in range(n0, n1)]
    else: N = max(2, int(np.ceil(max(1, n1-n0-1)/d['fps']*d['keys']))+1); step = (n1-n0-1)/d['fps']/(N-1); T = [n0/d['fps']+i*step for i in range(N)]
    todo = [i for i in range(len(T)) if not (os.path.exists(f'{K}/{i:05d}.png') and (full or os.path.exists(f'{K}/{i:05d}.npz')))]
    if todo:
        bpy, m, S, d = quiet(stage, p); sc = bpy.context.scene; vl = sc.view_layers[0]; mv = quiet(bake, bpy, m, S, T); sc.frame_start = 0; sc.frame_end = len(T)-1
        if full: sc.render.use_motion_blur = True; sc.render.motion_blur_shutter = d['shutter']; sc.render.motion_blur_position = 'CENTER'
        else: vl.use_pass_vector = True; vl.use_pass_z = True
        still = not full and not mv; reg = d['region'] if full else None
        if d['pins']: pins(bpy, m, S, d, D, n0, n1)
        dump(words3d(), D+'/texts.json')
        for j, i in enumerate(todo):
            q = f'{K}/{i:05d}'
            if still and i and os.path.exists(f'{K}/00000.npz'): twin(f'{K}/00000.png', q+'.png'); twin(f'{K}/00000.npz', q+'.npz'); note(stage='trace', shot=name, i=j+1, n=len(todo), of=len(T), sec=0); continue
            sc.frame_set(i)
            if full and hasattr(m, 'shape'): m.shape(S, T[i])
            r = sc.render; r.use_border = r.use_crop_to_border = bool(reg and i)
            if reg: r.border_min_x, r.border_max_x, r.border_min_y, r.border_max_y = reg[0], reg[2], 1-reg[3], 1-reg[1]
            quiet(render, bpy, q+'_.png', None if full else q+'.exr')
            if reg and i: patch(K+'/00000.png', q+'_.png', reg)
            if not full: v, z = passes(q+'.exr'); np.savez(q+'_.npz', v=v.astype(np.float16), z=np.minimum(z, 6e4)); os.remove(q+'.exr')
            swap(q+'_.png', q+'.png'); full or swap(q+'_.npz', q+'.npz'); print(f'{name}: {j+1}/{len(todo)} traced, {SPENT:.0f} s each, about {SPENT*(len(todo)-j-1)/60:.0f} min left', flush=True); note(stage='trace', shot=name, i=len(T)-len(todo)+j+1, n=len(T), sec=round(SPENT, 2)); os.environ.get('PCM_JSON') and live(look8(q+'.png'))
    W, H_ = d['size']; mg = lambda w, h: np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32)); g = (*mg(W, H_), *mg(W//2, H_//2)); cache = {}
    def key(i):
        if i not in cache: [cache.pop(k) for k in list(cache) if k < i-2]; cache[i] = Key(f'{K}/{i:05d}.png', f'{K}/{i:05d}.npz', i == 0, i == len(T)-1, (W, H_))
        return cache[i]
    for n in range(n0, n1):
        i = n-n0
        if full:
            im = cv2.imread(f'{K}/{i:05d}.png', cv2.IMREAD_UNCHANGED).astype(np.float32)/65535; al = im.shape[2] == 4
            if al: im[..., :3] = im[..., :3]**2.2*im[..., 3:]
            else: im = im**2.2
            im = np.maximum(0, cv2.resize(im, (W, H_), interpolation=cv2.INTER_LANCZOS4))
        else:
            x = min(len(T)-1-1e-6, i/d['fps']/step); k = int(x); al = key(k).a; im, v = between(key(k), key(k+1), x-k, g); im = shutter(im, v/(step*d['fps']), d['shutter'], g)
        i % 10 == 9 and note(stage='between', shot=name, i=i+1, n=n1-n0)
        o = f'{D}/f{n:05d}.'+('webp' if al else 'jpg'); finish(im, o, al)
    dump(dict(hash=h, a=n0, b=n1, ext='webp' if al else 'jpg', fps=d['fps'], pins=json.load(open(D+'/pins.json')) if d['pins'] else None, texts=json.load(open(D+'/texts.json')) if os.path.exists(D+'/texts.json') else []), st); print(f'{name}: {n1-n0} frames in {D}, {(time.time()-t0)/60:.1f} min')
def look8(p): im = cv2.imread(p, cv2.IMREAD_UNCHANGED); im = (im/257).astype(np.uint8) if im.dtype == np.uint16 else im; return im[..., :3]
def read(p):
    try: return json.load(open(p, encoding='utf8'))
    except (OSError, ValueError): return {}
def words3d(): return list(dict.fromkeys(getattr(sys.modules.get('studio'), 'TEXTS', [])))
def still(p, ts, spp, scale):
    bpy, m, S, d = quiet(stage, p, spp, scale, True); name = os.path.splitext(os.path.basename(p))[0]; os.makedirs('work/looks', exist_ok=True); R = []; json.dump(words3d(), open(f'work/looks/{name}.texts.json', 'w'), ensure_ascii=False); ts = ts or [d['a'], (d['a']+d['b'])/2, d['b']-.04]
    for t in ts:
        t1 = time.time(); m.pose(S, t); hasattr(m, 'shape') and m.shape(S, t); q = f'work/looks/{name}_{t:.2f}.png'; quiet(render, bpy, q); im = cv2.imread(q, cv2.IMREAD_UNCHANGED); im = (im/257).astype(np.uint8) if im.dtype == np.uint16 else im
        if im.shape[2] == 4: a = im[..., 3:]/255; im = (im[..., :3]*a+128*(1-a)).astype(np.uint8)
        R.append(im.copy()); print(f'{t:.2f} s: {time.time()-t1:.0f} s')
    if d['pins']: q = 'work/looks/_pins/'+name; os.makedirs(q, exist_ok=True); n0, n1 = round(d['a']*d['fps']), round(d['b']*d['fps']); pins(bpy, m, S, d, q, n0, n1); json.dump(dict(a=n0, b=n1, fps=d['fps'], pins=json.load(open(q+'/pins.json'))), open(q+'/state.json', 'w'))      # pin() works before anything is traced
    cv2.imwrite(f'work/looks/{name}.jpg', np.hstack(R), [1, 93]); print(f'work/looks/{name}.jpg')
def block(p, step=2):
    """movement check: tiny, almost no light, every second frame"""
    bpy, m, S, d = quiet(stage, p, 2, .22, True); name = os.path.splitext(os.path.basename(p))[0]; os.makedirs('work/looks', exist_ok=True); c = bpy.context.scene.cycles; c.max_bounces = 1; o = f'work/looks/{name}_block.mp4'; n = range(round(d['a']*d['fps']), round(d['b']*d['fps']), step); W = H_ = 0; ff = None
    for f in n:
        m.pose(S, f/d['fps']); hasattr(m, 'shape') and m.shape(S, f/d['fps']); quiet(render, bpy, TMP+'/_b.png'); im = cv2.imread(TMP+'/_b.png'); im = im[:im.shape[0]//2*2, :im.shape[1]//2*2]
        if not ff: ff = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{im.shape[1]}x{im.shape[0]}', '-r', str(d['fps']/step), '-i', '-', '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', o], stdin=subprocess.PIPE)
        ff.stdin.write(im.tobytes())
    ff.stdin.close(); ff.wait(); print(o)
if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument('do', choices=['still', 'block', 'shoot']); a.add_argument('rest', nargs='+'); a.add_argument('--spp', type=int, default=8); a.add_argument('--scale', type=float, default=.4); x = a.parse_args(); ps = [r for r in x.rest if r.endswith('.py')]; ts = [float(r) for r in x.rest if not r.endswith('.py')]
    if len(ps) > 1: sys.exit(max(subprocess.run([sys.executable, os.path.abspath(__file__), x.do, p, *map(str, ts), '--spp', str(x.spp), '--scale', str(x.scale)]).returncode for p in ps))      # a clean Blender for every shot
    for p in ps: still(p, ts, x.spp, x.scale) if x.do == 'still' else block(p) if x.do == 'block' else shoot(p)
