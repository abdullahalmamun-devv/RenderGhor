"""A film studio on the CPU: Blender Cycles, light that is calculated, not faked. 1 unit = 1 cm, real sizes, real lenses.
A shot file (shots/<name>.py) starts with `from studio import *`, sets SHOT = dict(a=.., b=..), builds once in build(S) and moves things in pose(S, t). See references/realism.md."""
import bpy, bmesh, math, os, sys, json, random
import numpy as np
from mathutils import Vector, Matrix, Euler, noise as _noise
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import haven
D = bpy.data; V = Vector; rad = math.radians; noise = _noise.noise            # noise((x, y, z)) -> -1..1, smooth
def hexc(h):                                             # '#RRGGBB' -> linear RGBA
    h = '#'+''.join(q*2 for q in h[1:]) if len(h) == 4 else h; f = lambda v: v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4; return (*[f(int(h[i:i+2], 16)/255) for i in (1, 3, 5)], 1)
def link(o): bpy.context.collection.objects.link(o); return o
def smooth(o, angle=35):
    me = o.data; me.polygons.foreach_set('use_smooth', [True]*len(me.polygons)); me.set_sharp_from_angle(angle=rad(angle)); return o
def mod(o, kind, **k):
    m = o.modifiers.new(kind.lower(), kind); [setattr(m, a, v) for a, v in k.items()]; return m
def apply(o):                                            # bake the modifiers into the mesh
    dg = bpy.context.evaluated_depsgraph_get(); me = D.meshes.new_from_object(o.evaluated_get(dg)); o.modifiers.clear(); o.data = me; return o
def empty(name='empty', *kids):
    e = link(D.objects.new(name, None)); [setattr(k, 'parent', e) for k in kids]; return e
# ---------------------------------------------------------------- curves for movement: no jumps in speed
def ease(x): x = min(1, max(0, x)); return x*x*x*(x*(6*x-15)+10)                 # minimum jerk: starts and stops like a hand
def mix(a, b, k): return a+(b-a)*k
def path(t, keys):
    """one unbroken curve through [(second, value or tuple), ...]; speed is continuous through every key (Catmull-Rom in time)"""
    T = [k[0] for k in keys]; P = [np.atleast_1d(np.array(k[1], float)) for k in keys]
    if len(T) == 1: r = P[0]
    else:
        def sl(i):
            if i == 0: return (P[1]-P[0])/(T[1]-T[0])*.0
            if i == len(T)-1: return (P[-1]-P[-2])*.0
            a, b = (P[i]-P[i-1])/(T[i]-T[i-1]), (P[i+1]-P[i])/(T[i+1]-T[i]); w = (T[i+1]-T[i])/(T[i+1]-T[i-1]); s = a*w+b*(1-w); return np.where(a*b <= 0, 0, np.sign(s)*np.minimum(np.abs(s), 3*np.minimum(np.abs(a), np.abs(b))))
        t = min(T[-1], max(T[0], t)); i = min(len(T)-2, max(0, int(np.searchsorted(T, t, 'right'))-1)); h = T[i+1]-T[i]; u = (t-T[i])/h; r = (2*u**3-3*u*u+1)*P[i]+(u**3-2*u*u+u)*h*sl(i)+(-2*u**3+3*u*u)*P[i+1]+(u**3-u*u)*h*sl(i+1)
    return float(r[0]) if np.ndim(keys[0][1]) == 0 else tuple(float(x) for x in r)
def hand(t, seed=0, amp=1.): return tuple(amp*(_noise.noise((t*f+seed*7, seed, k*9.1))+.5*_noise.noise((t*f*2.1, seed+3, k*5.7))) for k, f in enumerate((.35, .42, .3)))       # a held camera breathes
# ---------------------------------------------------------------- materials. Nothing real is one flat colour or perfectly smooth
class Mat:
    def __init__(s, name): s.m = D.materials.new(name); s.m.use_nodes = True; s.t = s.m.node_tree; s.b = s.t.nodes['Principled BSDF']; s.out = s.t.nodes['Material Output']; s.co = None
    def node(s, kind, **k):
        n = s.t.nodes.new(kind)
        for a, v in k.items(): setattr(n, a, v)
        return n
    def wire(s, a, b): s.t.links.new(a, b); return b
    def set(s, **k):
        for a, v in k.items(): s.b.inputs[a.replace('_', ' ')].default_value = v
        return s
    def coord(s):
        if not s.co: s.co = s.node('ShaderNodeTexCoord')
        return s.co
    def noise(s, scale, detail=3, rough=.5, coord='Object', stretch=(1, 1, 1)):
        n = s.node('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = scale; n.inputs['Detail'].default_value = detail; n.inputs['Roughness'].default_value = rough; mp = s.node('ShaderNodeMapping'); mp.inputs['Scale'].default_value = stretch; s.wire(s.coord().outputs[coord], mp.inputs['Vector']); s.wire(mp.outputs[0], n.inputs['Vector']); return n.outputs[0]
    def ramp(s, src, a, b, lo=0., hi=1.): r = s.node('ShaderNodeMapRange'); [setattr(r.inputs[n], 'default_value', v) for n, v in (('From Min', a), ('From Max', b), ('To Min', lo), ('To Max', hi))]; s.wire(src, r.inputs['Value']); return r.outputs[0]
    def bump(s, src, dist=.01, strength=1.): n = s.node('ShaderNodeBump'); n.inputs['Distance'].default_value = dist; n.inputs['Strength'].default_value = strength; s.wire(src, n.inputs['Height']); p = s.b.inputs['Normal'].links; p and s.wire(p[0].from_socket, n.inputs['Normal']); s.wire(n.outputs[0], s.b.inputs['Normal']); return s
    def worn(s, r=.3, var=.08, scale=1.2): s.wire(s.ramp(s.noise(scale, 5, .62), .3, .7, max(0, r-var), min(1, r+var)), s.b.inputs['Roughness']); return s       # handled surfaces shine unevenly
    def image(s, path, sock='Base Color', srgb=True, coord='UV'): n = s.node('ShaderNodeTexImage'); n.image = path if hasattr(path, 'pixels') else D.images.load(os.path.abspath(path), check_existing=True); n.image.colorspace_settings.name = 'sRGB' if srgb else 'Non-Color'; n.interpolation = 'Cubic'; s.wire(s.coord().outputs[coord], n.inputs['Vector']); sock and s.wire(n.outputs['Color'], s.b.inputs[sock]); return n
    def absorb(s, col, density): n = s.node('ShaderNodeVolumeAbsorption'); n.inputs['Color'].default_value = hexc(col); n.inputs['Density'].default_value = density; s.wire(n.outputs[0], s.out.inputs['Volume']); return s
def plastic(col='#f2f1ec', rough=.32, soft=.25, grain=.0006): m = Mat('plastic').set(Base_Color=hexc(col), IOR=1.49, Subsurface_Weight=soft, Subsurface_Radius=(.35, .3, .26), Subsurface_Scale=1.); m.worn(rough, .05, .9); m.bump(m.noise(.55, 2), .012); m.bump(m.noise(45, 2), grain); return m      # wavy mould + fine grain; soft: light bleeds in
def rubber(col='#1b1b1c'): m = Mat('rubber').set(Base_Color=hexc(col), IOR=1.5); m.worn(.62, .07, 2); m.bump(m.noise(60, 3), .001); return m
def glass(col='#ffffff', rough=0., ior=1.5): m = Mat('glass').set(Base_Color=hexc(col), Roughness=rough, IOR=ior, Transmission_Weight=1.); m.bump(m.noise(.35, 2), .01); return m
def liquid(col='#c9730a', density=.5, ior=1.42, cloudy=0.): m = Mat('liquid').set(Roughness=0., IOR=ior, Transmission_Weight=1.-cloudy, Base_Color=(1, 1, 1, 1) if cloudy < .5 else hexc(col)); m.absorb(col, density); return m                 # colour comes from depth: thin is pale, deep is dark
def cream(col='#fbf4e8', rough=.22): m = Mat('cream').set(Base_Color=hexc(col), IOR=1.45, Subsurface_Weight=1., Subsurface_Radius=(.7, .45, .3), Subsurface_Scale=.6); m.worn(rough, .05, 2); return m
def metal(col='#d9d9d6', rough=.22, brushed=None, aniso=.0):
    m = Mat('metal').set(Base_Color=hexc(col), Metallic=1., Anisotropic=aniso); m.worn(rough, .05, 1.5)
    if brushed: m.bump(m.noise(18, 4, .6, 'Object', dict(x=(.05, 3, 3), y=(3, .05, 3), z=(3, 3, .05), ring=(1, 1, 22))[brushed]), .002)
    return m
def chrome(): return metal('#e8e8ea', .05)
def gold(rough=.2): return metal('#e2a94c', rough)
def paper(img=None, col='#f7f3ea', rough=.6, fibre=.0025, film=0.):
    m = Mat('paper').set(Base_Color=hexc(col), IOR=1.45, Coat_Weight=film, Coat_Roughness=.18); img and m.image(img); m.worn(rough, .06, 3); m.bump(m.noise(30, 6, .7), fibre); return m                                          # film .3 to .8: laminated label
def concrete(col='#a8a39b'): m = Mat('concrete'); a, b = hexc(col), hexc(col); n = m.noise(.25, 8, .65); r = m.node('ShaderNodeValToRGB'); r.color_ramp.elements[0].position = .32; r.color_ramp.elements[1].position = .7; r.color_ramp.elements[0].color = (*[v*.72 for v in a[:3]], 1); r.color_ramp.elements[1].color = (*[min(1, v*1.18) for v in b[:3]], 1); m.wire(n, r.inputs[0]); m.wire(r.outputs[0], m.b.inputs['Base Color']); m.worn(.8, .1, 1); m.bump(m.noise(3, 8, .7), .03); return m
def paint(col, rough=.5): m = Mat('paint').set(Base_Color=hexc(col), IOR=1.45); m.worn(rough, .05, .4); m.bump(m.noise(9, 4), .004); return m
def fabric(col='#c9b59a', scale=1.): m = Mat('fabric').set(Base_Color=hexc(col), Sheen_Weight=.35, Sheen_Roughness=.4, Roughness=.85); w = m.node('ShaderNodeTexWave'); w.inputs['Scale'].default_value = 14*scale; w2 = m.node('ShaderNodeTexWave', bands_direction='Y'); w2.inputs['Scale'].default_value = 14*scale; [m.wire(m.coord().outputs['UV'], x.inputs['Vector']) for x in (w, w2)]; mx = m.node('ShaderNodeMath', operation='MULTIPLY'); m.wire(w.outputs['Fac'] if 'Fac' in w.outputs else w.outputs[1], mx.inputs[0]); m.wire(w2.outputs['Fac'] if 'Fac' in w2.outputs else w2.outputs[1], mx.inputs[1]); m.bump(mx.outputs[0], .012); return m
def satin(col='#d8cbb4'): m = Mat('satin').set(Base_Color=hexc(col), Roughness=.32, Anisotropic=.6, Sheen_Weight=.25, Specular_IOR_Level=.6); return m
def glow(col='#ffffff', power=5.): m = Mat('glow').set(Emission_Color=hexc(col), Emission_Strength=power, Base_Color=(0, 0, 0, 1)); return m
def surface(tid, size=60., res='2k', rough=1., disp=0.):
    """a scanned surface from the library (marble_01, rough_linen, ...), tiled every `size` cm; put it on objects with box or flat UV"""
    f = haven.texture(tid, res); m = Mat(tid); mp = m.node('ShaderNodeMapping'); k = 1/size; mp.inputs['Scale'].default_value = (k, k, k); m.wire(m.coord().outputs['Object'], mp.inputs['Vector'])
    def im(p, srgb): n = m.node('ShaderNodeTexImage', projection='BOX', projection_blend=.2); n.image = D.images.load(p, check_existing=True); n.image.colorspace_settings.name = 'sRGB' if srgb else 'Non-Color'; m.wire(mp.outputs[0], n.inputs['Vector']); return n.outputs['Color']
    'color' in f and m.wire(im(f['color'], 1), m.b.inputs['Base Color'])
    if 'rough' in f: q = m.node('ShaderNodeMath', operation='MULTIPLY'); q.inputs[1].default_value = rough; m.wire(im(f['rough'], 0), q.inputs[0]); m.wire(q.outputs[0], m.b.inputs['Roughness'])
    if 'height' in f: m.bump(im(f['height'], 0), max(.02, disp or size*.004))
    return m
def tone(m, k=1., tint=(1, 1, 1)):
    """lighter, darker or tinted scan: tone(surface('painted_plaster_wall', 95), 2., (1, .97, .9))"""
    l = m.b.inputs['Base Color'].links[0].from_socket; n = m.node('ShaderNodeMix', data_type='RGBA', blend_type='MULTIPLY', clamp_result=True); n.inputs[0].default_value = 1; m.wire(l, n.inputs[6]); n.inputs[7].default_value = (*[k*q for q in tint], 1); m.wire(n.outputs[2], m.b.inputs['Base Color']); return m
def through(m, col):
    """light passes through glass or liquid and colours the shadow: without it a bottle throws a black one. col: linear rgb, e.g. (.46, .17, .035)"""
    lp, tr, mx = m.node('ShaderNodeLightPath'), m.node('ShaderNodeBsdfTransparent'), m.node('ShaderNodeMixShader'); tr.inputs[0].default_value = (*col, 1); m.wire(lp.outputs['Is Shadow Ray'], mx.inputs[0]); m.wire(m.b.outputs[0], mx.inputs[1]); m.wire(tr.outputs[0], mx.inputs[2]); m.wire(mx.outputs[0], m.out.inputs['Surface']); return m
def _m(m): return m.m if isinstance(m, Mat) else m
# ---------------------------------------------------------------- geometry
def lathe(name, pts, m, seg=160, round_=0., auto=35):
    """turned body. pts [(radius, height), ...] from the axis at the bottom, up the outside, (down the inside), back to the axis. round_: bevel every corner by this many cm"""
    if round_: pts = soften(pts, round_)
    me = D.meshes.new(name); N = len(pts); a = [(i/seg-.5)*2*math.pi for i in range(seg+1)]; me.from_pydata([(r*math.sin(q), -r*math.cos(q), z) for q in a[:-1] for r, z in pts], [], [(i*N+j, ((i+1) % seg)*N+j, ((i+1) % seg)*N+j+1, i*N+j+1) for i in range(seg) for j in range(N-1)]); uv = me.uv_layers.new(name='UV'); zs = [p[1] for p in pts]; z0, z1 = min(zs), max(zs)
    q = np.empty(len(me.loops)*2, np.float32); li = 0
    for i in range(seg):
        for j in range(N-1):
            for u, k in ((i, j), (i+1, j), (i+1, j+1), (i, j+1)): q[li] = u/seg; q[li+1] = (pts[k][1]-z0)/max(1e-6, z1-z0); li += 2
    uv.data.foreach_set('uv', q); me.update(); bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5); bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-6); bm.to_mesh(me); bm.free(); me.materials.append(_m(m)); return smooth(link(D.objects.new(name, me)), auto)
def soften(pts, r):
    """round corners of a profile; r: one radius, or a list per point"""
    o = []
    for i, p in enumerate(pts):
        k = r[i] if isinstance(r, (list, tuple)) else r
        if i in (0, len(pts)-1) or not k: o.append(tuple(p)); continue
        P, A, B = (np.array(x, float) for x in (p, pts[i-1], pts[i+1])); la, lb = np.linalg.norm(A-P), np.linalg.norm(B-P); k = min(k, la*.48, lb*.48)
        if k < 1e-4: o.append(tuple(p)); continue
        a, b = P+(A-P)*k/la, P+(B-P)*k/lb; o += [tuple((1-t)**2*a+2*(1-t)*t*P+t*t*b) for t in np.linspace(0, 1, 7)]
    return o
def relathe(o, pts, seg=160, round_=0.):
    """new profile for a lathe() object: a rising liquid level, a squeezed tube. Call it in shape(S, t) of a mode='full' shot"""
    m = o.data.materials[0]; q = lathe('tmp', pts, m, seg, round_); old = o.data; o.data = q.data; D.objects.remove(q); D.meshes.remove(old); return o
def stream(o, top, bottom, r0, r1, t, m=None, wob=.12, seed=0):
    """falling liquid: thick at the top, thinner by gravity, with waves that run down. o: None the first time. Rebuild in shape()"""
    n, k = 70, 40; me = D.meshes.new('stream'); H = top[2]-bottom[2]; Vv = []
    for j in range(n+1):
        u = j/n; z = top[2]-H*u; r = max(r1, r0/(1+2.2*u)**.5); w = 1+wob*_noise.noise((0, u*7-t*9, seed)); x = top[0]+(bottom[0]-top[0])*u+.25*r*_noise.noise((u*3-t*4, 5, seed)); y = top[1]+(bottom[1]-top[1])*u+.25*r*_noise.noise((u*3-t*4, 9, seed)); fl = 1+2.2*max(0, (u-.965)/.035)**2
        for i in range(k): a = i/k*2*math.pi; q = r*w*fl*(1+.06*_noise.noise((math.cos(a), math.sin(a), u*5-t*8))); Vv.append((x+q*math.cos(a), y+q*math.sin(a), z))
    F = [(j*k+i, (j+1)*k+i, (j+1)*k+(i+1) % k, j*k+(i+1) % k) for j in range(n) for i in range(k)]+[tuple(range(k)), tuple(n*k+i for i in range(k))[::-1]]; me.from_pydata(Vv, [], F)
    if o is None: o = link(D.objects.new('stream', me)); me.materials.append(_m(m))
    else: old = o.data; me.materials.append(old.materials[0]); o.data = me; D.meshes.remove(old)
    return smooth(o, 60)
def profile(path='tex/profile.json'):
    """measured silhouette (film.py silhouette): P['body'] points for lathe(), P['wall'] the label zone, P['cap'] where the closure begins"""
    return json.load(open(path))
def label(r, y0, y1, img, m=None, thick=.012, seam=True, r_top=None, film=.35, wrap=360):
    """a printed sheet stuck on a round body: its own thickness, its own shine, a seam at the back. img: 360 degree art, front in the middle"""
    m = m or paper(img, film=film); half = wrap/2; seg = 220; me = D.meshes.new('label'); r1 = r_top or r; Vv, F, U = [], [], []; ang = np.linspace(-half, half, seg+1)*math.pi/180
    for a in ang:
        e = .02*max(0, (abs(a)*180/math.pi-half+3)/3)**2 if seam else 0                # the last degrees lift a hair
        for q, y in ((r+e, y0), (r+thick+e, y0+.006), (r1+thick+e, y1-.006), (r1+e, y1)): Vv.append((q*math.sin(a), -q*math.cos(a), y))
    for i in range(seg):
        for j in range(3): F.append((i*4+j, (i+1)*4+j, (i+1)*4+j+1, i*4+j+1))
    me.from_pydata(Vv, [], F); uv = me.uv_layers.new(name='UV'); 
    for p in me.polygons:
        for l in p.loop_indices: v = me.loops[l].vertex_index; uv.data[l].uv = ((ang[v//4]*180/math.pi+half)/wrap, min(1, max(0, (Vv[v][2]-y0)/(y1-y0))))
    me.materials.append(_m(m)); o = link(D.objects.new('label', me)); smooth(o, 60); o['mat'] = m.m.name; return o
def box(name, w, d, h, m, bevel=.08, seg=3): bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1); [setattr(v, 'co', V((v.co.x*w, v.co.y*d, (v.co.z+.5)*h))) for v in bm.verts]; me = D.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(_m(m)); o = link(D.objects.new(name, me)); bevel and mod(o, 'BEVEL', width=bevel, segments=seg, limit_method='ANGLE'); return smooth(apply(o) if bevel else o, 40)
def device(img, w=7.4, d=.8, r=1.05, rim=.22, body='#26272b', bright=1.4):
    """a plain phone or tablet of no brand with a real interface picture (film.py capture) on its lit screen. Stands upright, bottom at z 0, faces the camera. The height follows from the picture"""
    im = D.images.load(os.path.abspath(img), check_existing=True); sw = w-2*rim; sh = sw*im.size[1]/im.size[0]; h = sh+2*rim
    def rounded(W, H, R, z0, n=14): return [(cx+R*math.cos(a), cz+R*math.sin(a)) for cx, cz, a0 in ((W/2-R, z0+H-R, 0), (-W/2+R, z0+H-R, 1), (-W/2+R, z0+R, 2), (W/2-R, z0+R, 3)) for a in ((a0+i/n)*math.pi/2 for i in range(n+1))]
    o = outline([rounded(w, h, r, 0)], d, metal(body, .32), .12, 'device'); front = outline([rounded(w-.16, h-.16, r-.08, .08)], .03, plastic('#08080a', .06, 0, 0), .01, 'bezel'); front.location.y = -d/2-.012
    P = rounded(sw, sh, r-rim, rim); me = D.meshes.new('screen'); me.from_pydata([(x, 0, z) for x, z in P], [], [tuple(range(len(P)))]); uv = me.uv_layers.new(); [setattr(uv.data[l.index], 'uv', ((me.vertices[l.vertex_index].co.x+sw/2)/sw, (me.vertices[l.vertex_index].co.z-rim)/sh)) for l in me.loops]
    m = Mat('screen').set(Base_Color=(0, 0, 0, 1), Roughness=.08, IOR=1.5, Emission_Strength=bright); n = m.image(img, None); m.wire(n.outputs['Color'], m.b.inputs['Emission Color']); me.materials.append(_m(m)); f = link(D.objects.new('screen', me)); f.location.y = -d/2-.035
    g = empty('device', o, front, f); g['height'] = h; return g
def carton(w, d, h, faces, edge='#f4f0e6', film=.25):
    """printed box: board thickness, soft folded edges, lid seam. faces: {front, back, left, right, top: image path}"""
    base = paper(col=edge); o = box('carton', w, d, h, base, .05, 3); g = [o]; e = .004
    for k, p in faces.items():
        W, H = (w, h) if k in ('front', 'back') else (d, h) if k in ('left', 'right') else (w, d); me = D.meshes.new(k); me.from_pydata([(-W/2+.05, 0, .05), (W/2-.05, 0, .05), (W/2-.05, 0, H-.05), (-W/2+.05, 0, H-.05)], [], [(0, 1, 2, 3)]); uv = me.uv_layers.new(); [setattr(uv.data[i], 'uv', q) for i, q in enumerate(((0, 0), (1, 0), (1, 1), (0, 1)))]; me.materials.append(_m(paper(p, film=film))); f = link(D.objects.new(k, me)); g.append(f)
        f.location, f.rotation_euler = {'front': ((0, -d/2-e, 0), (0, 0, 0)), 'back': ((0, d/2+e, 0), (0, 0, math.pi)), 'left': ((-w/2-e, 0, 0), (0, 0, -math.pi/2)), 'right': ((w/2+e, 0, 0), (0, 0, math.pi/2)), 'top': ((0, -d/2, h+e), (-math.pi/2, 0, 0))}[k]
    seam = box('seam', w*.985, .03, .03, paper(col='#8d8578'), 0); seam.location = (0, -d/2+.12, h-.012); return empty('carton', *g, seam)
def outline(rings, depth, m, bevel=.05, name='flat'):
    """a flat thing cut from a sheet: tag, comb, leaf, sign, tool. rings [[(x, z), ...] outer, holes ...] in cm (shapely unions help). Stands upright, faces the camera"""
    cu = D.curves.new(name, 'CURVE'); cu.dimensions = '2D'; cu.fill_mode = 'BOTH'; cu.extrude = max(.001, depth/2-bevel); cu.bevel_depth = bevel; cu.bevel_resolution = 4; cu.offset = -bevel*.5
    for c in rings:
        c = c[:-1] if tuple(c[0]) == tuple(c[-1]) else c; sp = cu.splines.new('POLY'); sp.points.add(len(c)-1); sp.use_cyclic_u = True
        for p, (x, y) in zip(sp.points, c): p.co = (x, y, 0, 1)
    t = link(D.objects.new('t', cu)); me = D.meshes.new_from_object(t.evaluated_get(bpy.context.evaluated_depsgraph_get())); D.objects.remove(t); me.transform(Matrix.Rotation(math.pi/2, 4, 'X')); me.materials.clear(); me.materials.append(_m(m)); return smooth(link(D.objects.new(name, me)), 40)
def pouch(w, h, front, back=None, fill=1., zipper=True, seed=3, film=.55, steps=34):
    """a filled bag: two sheets, sealed all round, blown up by a cloth simulation so that the creases are real"""
    random.seed(seed); nx, ny = 56, int(56*h/w); me = D.meshes.new('pouch'); Vv, F, U = [], [], []
    for s in (-1, 1):
        for j in range(ny+1):
            for i in range(nx+1): x, z = (i/nx-.5)*w, j/ny*h; ed = min(i, nx-i)/nx*w, min(j, ny-j)/ny*h; k = min(1, min(ed)/.6); Vv.append((x, s*(.02+.10*k*(1+.4*_noise.noise((x*.5, z*.5, s*3+seed)))), z)); U.append((i/nx if s < 0 else 1-i/nx, j/ny))
    n = (nx+1)*(ny+1)
    for s in range(2):
        for j in range(ny):
            for i in range(nx): a = s*n+j*(nx+1)+i; q = (a, a+1, a+nx+2, a+nx+1); F.append(q if s == 0 else q[::-1])
    me.from_pydata(Vv, [], F); uv = me.uv_layers.new(name='UV')
    for p in me.polygons:
        for l in p.loop_indices: uv.data[l].uv = U[me.loops[l].vertex_index]
    half = len(F)//2; me.materials.append(_m(paper(front, rough=.38, film=film, fibre=.0008))); me.materials.append(_m(paper(back or front, rough=.38, film=film, fibre=.0008))); [setattr(p, 'material_index', int(i >= half)) for i, p in enumerate(me.polygons)]
    o = link(D.objects.new('pouch', me)); bm = bmesh.new(); bm.from_mesh(me); b = [v for v in bm.verts if v.is_boundary]; bmesh.ops.remove_doubles(bm, verts=b, dist=.09); bm.to_mesh(me); bm.free()
    pin = o.vertex_groups.new(name='pin'); [pin.add([v.index], 1., 'REPLACE') for v in o.data.vertices if v.co.z > h*.93 and abs(v.co.y) < .1 and abs(v.co.x) > w*.47]
    c = mod(o, 'CLOTH'); s = c.settings; s.quality = 6; s.mass = .25; s.use_pressure = True; s.uniform_pressure_force = 4.2*fill; s.tension_stiffness = 60; s.compression_stiffness = 60; s.bending_stiffness = 3.; s.shrink_min = -.0; s.effector_weights.gravity = 0; s.vertex_group_mass = 'pin'; c.point_cache.frame_end = steps; sc = bpy.context.scene
    for f in range(1, steps+1): sc.frame_set(f)
    apply(o); sc.frame_set(1); z0 = min(v.co.z for v in o.data.vertices); o.data.transform(Matrix.Translation((0, 0, -z0))); smooth(o, 70); mod(o, 'SUBSURF', levels=1, render_levels=2); return o
def drape(size, z, m, over=(), steps=60, res=110, at=(0, 0), stiff=6., seed=0, folds=.12):
    """cloth dropped on things: real folds. over: objects it lands on (a floor box too). folds: how much too large the cloth is, 0 tight, .25 deep waves"""
    bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=res, y_segments=res, size=size/2, calc_uvs=True); [setattr(v, 'co', v.co+V((0, 0, .3*_noise.noise((v.co.x*.15, v.co.y*.15, seed))))) for v in bm.verts]; me = D.meshes.new('cloth'); bm.to_mesh(me); bm.free(); me.materials.append(_m(m)); o = link(D.objects.new('cloth', me)); o.location = (*at, z); hit = [mod(x, 'COLLISION') for x in over]
    for x in over: x.collision.thickness_outer = .08; x.collision.cloth_friction = 12
    c = mod(o, 'CLOTH'); s = c.settings; s.quality = 7; s.mass = .3; s.tension_stiffness = 15; s.compression_stiffness = 15; s.bending_stiffness = stiff*.1; s.shrink_min = s.shrink_max = -folds; c.collision_settings.distance_min = .06; c.point_cache.frame_end = steps; sc = bpy.context.scene; s.effector_weights.gravity = 8.
    for f in range(1, steps+1): sc.frame_set(f)
    apply(o); sc.frame_set(1); [x.modifiers.remove(q) for x, q in zip(over, hit)]; mod(o, 'SOLIDIFY', thickness=.05); mod(o, 'SUBSURF', levels=1, render_levels=2); return smooth(o, 80)
TEXTS = []                                               # every word modelled in 3D, so that qa can read it
def text3d(s, font, size=3., depth=.35, bevel=.03, m=None, front=None):
    """solid letters in any script (HarfBuzz shapes the word first, so conjuncts are right). Origin: bottom centre. m: sides, front: face material"""
    TEXTS.append(s); import uharfbuzz as hb; from fontTools.ttLib import TTFont; from fontTools.pens.basePen import BasePen; import io
    f = TTFont(font); f.flavor = None; b = io.BytesIO(); f.save(b); face = hb.Face(b.getvalue()); F_ = hb.Font(face); bf = hb.Buffer(); bf.add_str(s); bf.guess_segment_properties(); hb.shape(F_, bf); gs = f.getGlyphSet(); od = f.getGlyphOrder(); k = size/f['head'].unitsPerEm; cu = D.curves.new('text', 'CURVE'); cu.dimensions = '2D'; cu.fill_mode = 'BOTH'; cu.extrude = depth/2; cu.bevel_depth = bevel; cu.bevel_resolution = 3; cu.resolution_u = 12
    class P(BasePen):
        def __init__(p, g, dx, dy): super().__init__(g); p.d = (dx, dy); p.c = None
        def q(p, v): return ((v[0]+p.d[0])*k, (v[1]+p.d[1])*k)
        def _moveTo(p, v): p.c = [[p.q(v), None, None]]
        def _curveToOne(p, a, b, c): p.c[-1][2] = p.q(a); p.c.append([p.q(c), p.q(b), None])
        def _lineTo(p, v): a = p.c[-1][0]; b = p.q(v); p._add(a, b)
        def _add(p, a, b): p.c[-1][2] = (a[0]+(b[0]-a[0])/3, a[1]+(b[1]-a[1])/3); p.c.append([b, (a[0]+(b[0]-a[0])*2/3, a[1]+(b[1]-a[1])*2/3), None])
        def _closePath(p):
            c = p.c
            if len(c) > 1 and max(abs(c[0][0][i]-c[-1][0][i]) for i in (0, 1)) < 1e-6: c[0][1] = c[-1][1]; c.pop()
            else: p._add(c[-1][0], c[0][0]); c[0][1] = c[-1][1]; c.pop()
            sp = cu.splines.new('BEZIER'); sp.bezier_points.add(len(c)-1); sp.use_cyclic_u = True
            for q, (co, l, r) in zip(sp.bezier_points, c): q.handle_left_type = q.handle_right_type = 'FREE'; q.co = (*co, 0); q.handle_left = (*(l or co), 0); q.handle_right = (*(r or co), 0)
    x = 0
    for i, ps in zip(bf.glyph_infos, bf.glyph_positions): p = P(gs, x+ps.x_offset, ps.y_offset); gs[od[i.codepoint]].draw(p); x += ps.x_advance
    for sp in cu.splines:
        for q in sp.bezier_points: q.co.x -= x*k/2; q.handle_left.x -= x*k/2; q.handle_right.x -= x*k/2
    c = link(D.objects.new('text', cu)); me = D.meshes.new_from_object(c.evaluated_get(bpy.context.evaluated_depsgraph_get())); D.objects.remove(c); m = m or metal(); me.materials.clear(); me.materials.append(_m(m)); me.materials.append(_m(front or m)); [setattr(p, 'material_index', int(p.normal.z > .9)) for p in me.polygons]; me.transform(Matrix.Rotation(math.pi/2, 4, 'X')); o = link(D.objects.new('text', me)); o['width'] = x*k; return smooth(o, 30)
def scan(mid, size=None, res='2k', height=None, pick=None):
    """a scanned real object from the library, standing on z=0 with its centre at the origin. size: longest side in cm (default: true size). pick: part of a name when the file holds several"""
    old = set(D.objects); bpy.ops.import_scene.gltf(filepath=haven.model(mid, res)); new = [o for o in D.objects if o not in old]; ms = [o for o in new if o.type == 'MESH' and (not pick or pick in o.name)]; bpy.context.view_layer.update(); me = []
    bm = bmesh.new(); mats = []
    for o in ms:
        d = o.data.copy(); d.transform(o.matrix_world); off = len(mats); mats += list(d.materials); [setattr(p, 'material_index', p.material_index+off) for p in d.polygons]; bm.from_mesh(d); D.meshes.remove(d)
    r = D.meshes.new(mid); bm.to_mesh(r); bm.free(); [r.materials.append(x) for x in mats]; [D.objects.remove(o) for o in new]; c = np.empty(len(r.vertices)*3); r.vertices.foreach_get('co', c); c = c.reshape(-1, 3); lo, hi = c.min(0), c.max(0); k = 1. if not (size or height) else (size/max(hi-lo) if size else height/(hi-lo)[2]); r.transform(Matrix.Scale(k, 4)@Matrix.Translation(-V(((lo[0]+hi[0])/2, (lo[1]+hi[1])/2, lo[2])))); return link(D.objects.new(mid, r))
def copies(o, n, place, seed=1):
    """n linked copies; place(i, rnd) -> (location, rotation, scale)"""
    R = random.Random(seed); out = []
    for i in range(n): q = link(D.objects.new(o.name, o.data)); l, r, s = place(i, R); q.location = l; q.rotation_euler = r; q.scale = (s,)*3; [q.modifiers.new(m.name, m.type) for m in o.modifiers if m.type == 'SUBSURF']; out.append(q)
    return out
def apart(P, r, fixed=(), rounds=9):
    """hard things do not run into each other: moves overlapping balls apart. P: (n, 3) positions, r: radius or n radii, fixed: [(x, y, radius)] upright things in the pile. Same input, same output: usable in pose()"""
    from scipy.spatial import cKDTree; P = np.array(P, float); r = np.broadcast_to(np.asarray(r, float), len(P))
    for _ in range(rounds):
        q = cKDTree(P).query_pairs(2*r.max(), output_type='ndarray')
        if len(q): a, b = q.T; d = P[b]-P[a]; l = np.linalg.norm(d, axis=1)+1e-6; v = d/l[:, None]*(np.maximum(0, r[a]+r[b]-l)*.42)[:, None]; np.add.at(P, a, -v); np.add.at(P, b, v)
        for x, y, R in fixed: d = P[:, :2]-(x, y); l = np.linalg.norm(d, axis=1)+1e-6; P[:, :2] += d/l[:, None]*np.maximum(0, R+r-l)[:, None]
    return P
def droplets(o, n=900, size=(.03, .16), seed=2, where=None, m=None):
    """condensation: flattened drops stuck to a surface, more small ones than large, none touching. where(point) -> True keeps it"""
    me = o.data; me.calc_loop_triangles(); R = np.random.default_rng(seed); T = [t for t in me.loop_triangles]; A_ = np.array([t.area for t in T]); idx = R.choice(len(T), n*2, p=A_/A_.sum()); bm = bmesh.new(); kept = []
    for i in idx:
        t = T[i]; a, b = R.random(2); a, b = (1-a, 1-b) if a+b > 1 else (a, b); p = [me.vertices[v].co for v in t.vertices]; q = p[0]+(p[1]-p[0])*a+(p[2]-p[0])*b
        if where and not where(q): continue
        s = size[0]+(size[1]-size[0])*R.random()**3.2
        if any((q-k).length < (s+j)*.95 for k, j in kept[-260:]): continue
        kept.append((q, s)); mt = Matrix.Translation(q)@t.normal.to_track_quat('Z', 'Y').to_matrix().to_4x4()@Matrix.Diagonal((s*R.uniform(.85, 1.1), s*R.uniform(.95, 1.25), s*.55, 1)); bmesh.ops.create_icosphere(bm, subdivisions=3 if s > .07 else 2, radius=1, matrix=mt)
        if len(kept) >= n: break
    d = D.meshes.new('drops'); bm.to_mesh(d); bm.free(); d.materials.append(_m(m or glass(ior=1.33))); w = link(D.objects.new('drops', d)); w.parent = o; return smooth(w, 80)
def blobs(pts, m, res=.12, name='blob'):
    """liquid from balls that melt together: pts [(x, y, z, radius), ...]. Rebuild it in pose() for moving liquid (such shots render every frame)"""
    o = D.objects.get(name)
    if not o: mb = D.metaballs.new(name); mb.resolution = mb.render_resolution = res; mb.threshold = .12; o = link(D.objects.new(name, mb)); mb.materials.append(_m(m))
    mb = o.data; mb.elements.clear()
    for x, y, z, r in pts: e = mb.elements.new(); e.co = (x, y, z); e.radius = r*1.9; e.stiffness = 2.
    return o
# ---------------------------------------------------------------- the set
GPU_ = None; OLD = []                                      # OLD: cards that would work with a newer driver
def gpu():
    """the fastest thing in this machine that can trace: RTX card, Apple chip, or the processor. PCM_DEVICE=CPU|OPTIX|CUDA|METAL|HIP|ONEAPI forces one"""
    global GPU_
    want = os.environ.get('PCM_DEVICE', 'auto').upper()
    if want == 'CPU': GPU_ = ('CPU', []); return GPU_
    try: p = bpy.context.preferences.addons['cycles'].preferences
    except KeyError: GPU_ = ('CPU', []); return GPU_
    for k in ([want] if want != 'AUTO' else ['OPTIX', 'CUDA', 'METAL', 'HIP', 'ONEAPI']):
        try: p.compute_device_type = k; p.get_devices()
        except (TypeError, RuntimeError): continue             # this build or this system does not know it
        on = [d for d in p.devices if d.type == k]; OLD.extend(d.name for d in on if not getattr(d, 'meets_driver_requirement', True) and d.name not in OLD); on = [d for d in on if getattr(d, 'meets_driver_requirement', True)]
        for d in p.devices: d.use = d in on if k != 'CPU' else True
        if on: GPU_ = (k, [d.name for d in on]); return GPU_
    if want != 'AUTO' and not os.environ.get('PCM_TEST'): sys.exit(f'STOP: the {want} graphics card that was chosen is not there any more. Test it again.')
    GPU_ = ('CPU', []); return GPU_
class Studio:
    def __init__(s, size=(1080, 1920)):
        bpy.ops.wm.read_factory_settings(use_empty=True); s.s = bpy.context.scene; s.s.unit_settings.scale_length = .01; s.size = size; s.s.render.engine = 'CYCLES'; s.w = D.worlds.new('w'); s.s.world = s.w; s.w.use_nodes = True; c = D.cameras.new('cam'); s.c = link(D.objects.new('cam', c)); s.s.camera = s.c; c.sensor_fit = 'VERTICAL' if size[1] >= size[0] else 'HORIZONTAL'; c.sensor_height = c.sensor_width = 36; c.dof.use_dof = True; c.clip_start = .5; c.clip_end = 5000; s.grade()
    def grade(s, look='product', exposure=0.):
        """'product': pack colours stay as printed. 'film': highlights roll off like negative, colours calm down (moody scenes). 'film+': the same with more contrast"""
        v = s.s.view_settings; v.view_transform = 'Khronos PBR Neutral' if look == 'product' else 'AgX'; v.exposure = exposure; v.look = 'AgX - High Contrast' if look == 'film+' else 'AgX - Medium High Contrast' if look == 'film' else 'None'; return s
    def hdri(s, name='studio_small_09', strength=1., turn=0., seen=False, res='2k', blur=None):
        """light from a real place. seen=True shows it as the background (use res='4k' and a wide aperture)"""
        p = f"{bpy.utils.resource_path('LOCAL')}/datafiles/studiolights/world/{name}.exr"
        if not os.path.exists(p): p = haven.hdri(name, res)
        t = s.w.node_tree; t.nodes.clear(); n = t.nodes.new; o, b, e, m, c = n('ShaderNodeOutputWorld'), n('ShaderNodeBackground'), n('ShaderNodeTexEnvironment'), n('ShaderNodeMapping'), n('ShaderNodeTexCoord'); e.image = D.images.load(p, check_existing=True); m.inputs['Rotation'].default_value[2] = rad(turn); b.inputs[1].default_value = strength; l = t.links.new; l(c.outputs['Generated'], m.inputs['Vector']); l(m.outputs[0], e.inputs['Vector']); l(e.outputs[0], b.inputs[0]); l(b.outputs[0], o.inputs[0]); s.env = m; s.envb = b
        s.seen = seen; seen or s.sky('#9a9a9a'); return s
    def sky(s, *cols):
        """what the camera sees where nothing stands: one colour, or bottom to top several. The light still comes from hdri()"""
        t = s.w.node_tree; n = t.nodes.new; l = t.links.new; o = next(x for x in t.nodes if x.type == 'OUTPUT_WORLD'); mx, lp, em, rp, co, sp = n('ShaderNodeMixShader'), n('ShaderNodeLightPath'), n('ShaderNodeBackground'), n('ShaderNodeValToRGB'), n('ShaderNodeTexCoord'), n('ShaderNodeSeparateXYZ'); l(co.outputs['Window'], sp.inputs[0]); l(sp.outputs['Y'], rp.inputs[0]); l(rp.outputs[0], em.inputs[0]); e = rp.color_ramp.elements
        while len(e) < len(cols): e.new(.5)
        [(setattr(q, 'position', i/max(1, len(cols)-1)), setattr(q, 'color', hexc(k))) for i, (q, k) in enumerate(zip(list(e), cols))]; len(cols) == 1 and setattr(e[1], 'color', hexc(cols[0])); l(lp.outputs['Is Camera Ray'], mx.inputs[0]); l(s.envb.outputs[0], mx.inputs[1]); l(em.outputs[0], mx.inputs[2]); l(mx.outputs[0], o.inputs[0]); return s
    def back(s, col): s.s.render.film_transparent = True; s.bg = col; return s             # nothing behind the product: shot comes out with alpha
    def light(s, at, to=(0, 0, 6), w=30, h=60, power=300, col='#ffffff', spread=180, name='light'):
        """a softbox. power in watts at studio scale. Strips: w small, h large. spread < 90: honeycomb grid"""
        d = D.lights.new(name, 'AREA'); d.shape = 'RECTANGLE'; d.size = w; d.size_y = h; d.energy = power*1e4*.01; d.color = hexc(col)[:3]; d.spread = rad(spread); o = link(D.objects.new(name, d)); s.aim(o, at, to); return o
    def sun(s, elev=35, azim=-40, power=4., soft=.6, col='#fff1dc', name='sun'): d = D.lights.new(name, 'SUN'); d.energy = power; d.angle = rad(soft); d.color = hexc(col)[:3]; o = link(D.objects.new(name, d)); o.rotation_euler = (rad(90-elev), 0, rad(azim)); return o       # azim 0: from the camera side; -60: from the left
    def flame(s, at, power=3., soft=.4, col='#ffcf98'): d = D.lights.new('flame', 'POINT'); d.energy = power*1e4; d.shadow_soft_size = soft; d.color = hexc(col)[:3]; o = link(D.objects.new('flame', d)); o.location = at; o.visible_camera = False; return o      # candle, lamp, bulb. flicker: o.data.energy = P*(1+.05*noise((t*3.1, 1, 2))+.03*noise((t*8.3, 4, 2)))
    def only(s, light, objs): c = D.collections.new('only'); [c.objects.link(o) for o in objs]; light.light_linking.receiver_collection = c; return light      # this light touches these things alone: a near object no longer burns out
    def reflector(s, at, to, w, h, power, col='#ffb45c'): o = s.light(at, to, w, h, power, col); o.visible_camera = o.visible_diffuse = o.visible_glossy = o.visible_shadow = False; return o      # card behind a bottle: seen only through glass and liquid, makes amber glow
    def gobo(s, light, img_or_kind='window', dist=60, size=60):
        """something between the sun and the set: 'window', 'leaves' (scanned plant) or any object you made"""
        L = light.matrix_world.to_quaternion()@V((0, 0, 1)) if light.type == 'LIGHT' else V((0, -1, 1)); bpy.context.view_layer.update(); L = light.matrix_world.to_quaternion()@V((0, 0, 1)); at = L*dist+V((0, 0, 6))
        if img_or_kind == 'window': m = paint('#222222'); bars = [box('bar', size*1.6, .8, size*.06, m, 0) for _ in range(4)]+[box('bar', size*.06, .8, size*1.6, m, 0) for _ in range(4)]; [setattr(b, 'location', (0, 0, (i-1.5)*size*.38)) for i, b in enumerate(bars[:4])]; [setattr(b, 'location', ((i-1.5)*size*.38, 0, -size*.8)) for i, b in enumerate(bars[4:])]; g = empty('gobo', *bars)
        else: g = scan('fern_02', size) if img_or_kind == 'leaves' else img_or_kind
        g.location = at; g.rotation_mode = 'QUATERNION'; g.rotation_quaternion = L.to_track_quat('-Y', 'Z'); [setattr(o, 'visible_camera', False) for o in [g, *g.children]]; return g
    def aim(s, o, at, to, roll=0.): o.location = at; d = V(to)-V(at); q = d.to_track_quat('-Z', 'Y'); o.rotation_mode = 'QUATERNION'; o.rotation_quaternion = q@Euler((0, 0, rad(roll))).to_quaternion()
    def floor(s, m, z=0., curve=True, depth=70, width=400): 
        """seamless sweep; curve=False: endless table"""
        P = [(-160, 0), (depth, 0)]+[(depth+30*math.sin(a), 30-30*math.cos(a)) for a in np.linspace(0, math.pi/2, 16)[1:]]+[(depth+30, 400)] if curve else [(-160, 0), (900, 0)]; me = D.meshes.new('floor'); me.from_pydata([(x, y, q+z) for y, q in P for x in (-width/2, width/2)], [], [(2*i, 2*i+1, 2*i+3, 2*i+2) for i in range(len(P)-1)]); uv = me.uv_layers.new(); me.materials.append(_m(m)); o = link(D.objects.new('floor', me))
        for p in me.polygons:
            for l in p.loop_indices: c = me.vertices[me.loops[l].vertex_index].co; uv.data[l].uv = (c.x/40, (c.y+c.z)/40)
        return smooth(o, 80)
    def catch(s, z=0.): o = s.floor(paint('#808080'), z, False); o.is_shadow_catcher = True; return o                                  # shadow only, for composites
    def cam(s, at, to, lens=85, f=4., focus=None, roll=0., shake=0., t=0.):
        """real lens in mm (35 wide and close, 50 natural, 85 product, 135 compressed), real f-stop. focus: a point in space, or a distance in cm"""
        h = hand(t, 1, shake); s.aim(s.c, V(at)+V(h)*.6, V(to)+V(h)*.25, roll); s.c.data.lens = lens; s.c.data.dof.aperture_fstop = f; s.c.data.dof.focus_distance = focus if isinstance(focus, (int, float)) and focus else (V(focus if focus else to)-V(at)).length
    def frame(s, h, z=None, lens=85, share=.5, up=.0, side=0., yaw=0., tilt=4., **k):
        """product shot by intention: object h cm high fills `share` of the picture height. up/side shift the picture (share of its height). yaw, tilt: degrees round and above"""
        dist = h/share*lens/36; z = h/2 if z is None else z; vis = h/share; y, p = rad(yaw), rad(tilt); to = V((-side*vis*math.cos(y), -side*vis*math.sin(y), z-up*vis)); s.cam(to+V((math.sin(y)*math.cos(p), -math.cos(y)*math.cos(p), math.sin(p)))*dist, to, lens, **k)
    def quality(s, spp=10, scale=.67, bounces=8, noise=.02):
        r, c = s.s.render, s.s.cycles; kind, names = gpu(); r.resolution_x, r.resolution_y = s.size; r.resolution_percentage = round(scale*100); c.device = 'GPU' if kind != 'CPU' else 'CPU'; c.samples = spp; c.use_adaptive_sampling = spp > 24; c.adaptive_threshold = noise; c.adaptive_min_samples = max(4, spp//4); c.use_denoising = True; c.denoiser = 'OPENIMAGEDENOISE'; setattr(c, 'denoising_use_gpu', kind != 'CPU'); c.denoising_input_passes = 'RGB_ALBEDO_NORMAL'; c.denoising_prefilter = 'ACCURATE'; c.max_bounces = bounces; c.diffuse_bounces = 3; c.glossy_bounces = 4; c.transmission_bounces = bounces; c.transparent_max_bounces = bounces; c.volume_bounces = 0; c.sample_clamp_indirect = 6.; c.blur_glossy = .5; c.caustics_reflective = False; r.use_persistent_data = True; c.use_light_tree = True; c.seed = 7; return s
