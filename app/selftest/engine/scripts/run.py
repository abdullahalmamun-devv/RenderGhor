"""Renders an unpacked project ZIP from start to finish. The render tool calls it, it also works by hand:  python run.py [--quality preview|full|best] [--device auto|CPU|OPTIX|CUDA|METAL]   python run.py --test
Can be stopped at any time and started again: finished pictures are kept."""
import os, sys, json, subprocess, time, platform, glob
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, H); sys.dont_write_bytecode = True
def arg(n, d): return sys.argv[sys.argv.index('--'+n)+1] if '--'+n in sys.argv else d
os.environ.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', PCM_QUALITY=arg('quality', 'full'), PCM_DEVICE=arg('device', os.environ.get('PCM_DEVICE', 'auto')))
from common import note, brief, live
def say(m): print(m, flush=True)
def test():
    """a small traced picture: does the graphics card really work, and how fast is it?"""
    os.environ['PCM_TEST'] = '1'; import studio, shoot, bpy, cv2, tempfile; say('test: building a small scene'); d = tempfile.mkdtemp(); R = {}
    want = os.environ['PCM_DEVICE'].upper()
    if want not in ('AUTO', 'CPU') and studio.gpu()[0] != want: note(stage='device', kind='CPU', names=[], old=studio.OLD, ok=False, sec=0, system=platform.platform(), cpu=os.cpu_count()); say(f'no {want} device here'); sys.exit(4)
    def one(kind):
        os.environ['PCM_DEVICE'] = kind; S = studio.Studio((540, 960)); S.hdri('studio', .6); S.floor(studio.paint('#c8b8a0'), curve=False); S.light((-30, -30, 40), (0, 0, 5), 25, 25, 250); o = studio.lathe('b', [[0, 0], [3, 0], [3, 9], [1.4, 10.5], [1.4, 12], [0, 12]], studio.glass('#d9efe4')); studio.box('k', 4, 4, 4, studio.plastic('#c24a2c')).location = (5, 4, 0)
        S.frame(12, lens=70, tilt=8); S.quality(16, 1.); p = f'{d}/{kind}.png'; shoot.quiet(shoot._render, bpy, p); t = time.time(); shoot.quiet(shoot._render, bpy, p); return studio.GPU_, time.time()-t, shoot.look8(p)
    g, t, im = one(os.environ['PCM_DEVICE']); ok = 18 < float(im.mean()) < 245 and float(im.std()) > 8; live(im); note(stage='device', kind=g[0], names=g[1], old=studio.OLD, ok=ok, sec=round(t, 2), system=platform.platform(), cpu=os.cpu_count()); say(f'device {g[0]} {", ".join(g[1])}: {t:.2f} s for the test picture, {"fine" if ok else "the picture is empty"}')
    if not ok: sys.exit(3)
def step(name, cmd, **e):
    say('--- '+name); r = subprocess.run([sys.executable, *cmd], env={**os.environ, **e}).returncode
    if r: note(stage='failed', step=name, code=r); sys.exit(r if 0 < r < 126 else 1)
def main():
    if not os.path.exists('render.json'): sys.exit('render.json not found: run this inside the unpacked project')
    M = json.load(open('render.json', encoding='utf8')); t0 = time.time(); os.makedirs('out', exist_ok=True); os.makedirs('work', exist_ok=True); note(stage='start', shots=M['shots'], frames=M['frames'])
    for s in M['shots']: step('3D '+s['name'], [H+'/shoot.py', 'shoot', f"shots/{s['name']}.py"])
    v = ['--variant', M['variant']] if M.get('variant') else []; w = max(1, min((os.cpu_count() or 2)//2, 8)); step('pictures', [H+'/film.py', 'render', '--workers', str(w), *v]); note(stage='join'); step('sound', [H+'/film.py', 'join', 'film.mp4', '--force', *v]); check(M); note(stage='done', file='out/film.mp4', sec=round(time.time()-t0)); say(f'finished in {(time.time()-t0)/60:.1f} min: out/film.mp4')
def check(M):
    """every frame there, none black, the length right"""
    import cv2, numpy as np; note(stage='check'); c = cv2.VideoCapture('out/film.mp4'); n, black, last, stuck = 0, [], None, 0
    while 1:
        ok, im = c.read()
        if not ok: break
        q = cv2.resize(im, (54, 96), interpolation=cv2.INTER_AREA); n += 1; q.mean() < 3 and black.append(round(n/M['fps'], 2))
        if n == M['frames']//2: live(im)
    W, H_ = int(c.get(3)), int(c.get(4)); bad = ([f'{n} frames instead of {M["frames"]}'] if n != M['frames'] else [])+([f'black pictures at {black[:5]} s'] if black else [])+([f'{W}x{H_} instead of {M["size"]}'] if [W, H_] != M['size'] else []); note(stage='checked', ok=not bad, problems=bad); say('check: '+('; '.join(bad) or 'every frame is there'))
if __name__ == '__main__':
    if '--test' in sys.argv: test()
    else: main()
