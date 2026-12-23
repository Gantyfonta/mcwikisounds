"""3D meshes: a quad is [texture, tinted, [x,y,z,u,v]*4], corners TL,TR,BR,BL, u/v 0..1."""
import json, re, math, zipfile, tempfile, shutil
from pathlib import Path

def rot(p, o, angles):
    v = [p[i]-o[i] for i in range(3)]
    for axis, deg in enumerate(angles):
        if deg:
            a, b = (axis+1) % 3, (axis+2) % 3; t = math.radians(deg)
            v[a], v[b] = v[a]*math.cos(t)-v[b]*math.sin(t), v[a]*math.sin(t)+v[b]*math.cos(t)
    return [v[i]+o[i] for i in range(3)]

def corners(a, b):
    (x,y,z), (X,Y,Z) = a, b
    return {'north': [(X,Y,z),(x,Y,z),(x,y,z),(X,y,z)], 'south': [(x,Y,Z),(X,Y,Z),(X,y,Z),(x,y,Z)],
            'west': [(x,Y,z),(x,Y,Z),(x,y,Z),(x,y,z)], 'east': [(X,Y,Z),(X,Y,z),(X,y,z),(X,y,Z)],
            'up': [(x,Y,z),(X,Y,z),(X,Y,Z),(x,Y,Z)], 'down': [(x,y,Z),(X,y,Z),(X,y,z),(x,y,z)]}

def quad(tex, tint, pts, uvs):
    return [tex, tint, [round(n, 3) for p, t in zip(pts, uvs) for n in (*p, *t)]]

def java_mesh(elements, get):
    out = []
    for e in elements:
        a, b = e['from'], e['to']; r = e.get('rotation') or {}
        ang = [r.get(k, 0) for k in 'xyz']
        if 'axis' in r: ang['xyz'.index(r['axis'])] = r.get('angle', 0)
        auto = {'north': [16-b[0],16-b[1],16-a[0],16-a[1]], 'south': [a[0],16-b[1],b[0],16-a[1]],
                'west': [a[2],16-b[1],b[2],16-a[1]], 'east': [16-b[2],16-b[1],16-a[2],16-a[1]],
                'up': [a[0],a[2],b[0],b[2]], 'down': [a[0],16-b[2],b[0],16-a[2]]}
        for side, pts in corners(a, b).items():
            f = e.get('faces', {}).get(side); img = f and get(f.get('texture'))
            if not img: continue
            u, v, U, V = [n/16 for n in f.get('uv', auto[side])]
            uvs = [(u,v),(U,v),(U,V),(u,V)]; k = f.get('rotation', 0)//90
            uvs = uvs[-k:]+uvs[:-k] if k else uvs
            if ang != [0,0,0]:
                pts = [rot(p, r.get('origin', [8,8,8]), ang) for p in pts]
                if r.get('rescale') and 'axis' in r:
                    s = 1/math.cos(math.radians(r.get('angle', 0))); o = r.get('origin', [8,8,8]); i = 'xyz'.index(r['axis'])
                    pts = [[p[j] if j == i else o[j]+(p[j]-o[j])*s for j in range(3)] for p in pts]
            out.append(quad(img, int('tintindex' in f), pts, uvs))
    return out

def jsonc(p):
    s = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m[1] or '', p.read_text(encoding='utf-8-sig'), flags=re.S)
    return json.loads(re.sub(r',(\s*[}\]])', r'\1', s))

ALIAS = {'villager': 'villager_v2', 'zombie_villager': 'zombie_villager_v2', 'evoker': 'evocation_illager',
         'end_crystal': 'ender_crystal', 'experience_orb': 'xp_orb', 'experience_bottle': 'xp_bottle',
         'eye_of_ender': 'eye_of_ender_signal', 'firework_rocket': 'fireworks_rocket', 'tropical_fish': 'tropicalfish'}

class Bedrock:
    """Mob geometry from Mojang's bedrock-samples resource pack."""
    def __init__(self, src, out):
        src = Path(src); self.out = out
        if src.is_file():
            t = tempfile.mkdtemp(); zipfile.ZipFile(src).extractall(t); src = Path(t)
        ent = next(d for d in src.rglob('entity') if d.is_dir() and any(d.glob('*.entity.json')))
        self.root = ent.parent; self.clients = {}; self.geo = {}; self.used = set()
        for p in sorted(ent.glob('*.json')):
            try: d = jsonc(p)['minecraft:client_entity']['description']; self.clients[d['identifier'].split(':')[-1]] = d
            except Exception as ex: print('skipped', p.name, ex)
        for p in [*self.root.glob('models/entity/**/*.json'), *self.root.glob('models/*.json')]:
            try: j = jsonc(p)
            except Exception as ex: print('skipped', p.name, ex); continue
            for g in j.get('minecraft:geometry', []):
                d = g['description']; self.geo[d['identifier']] = dict(g, w=d.get('texture_width', 64), h=d.get('texture_height', 64))
            for k, g in j.items():
                if k.startswith('geometry.'):
                    name, _, parent = k.partition(':')
                    self.geo[name] = dict(g, parent=parent, w=g.get('texturewidth'), h=g.get('textureheight'))

    def resolve(self, name, depth=0):
        g = self.geo.get(name)
        if not g: return {}, 64, 64
        bones, w, h = self.resolve(g['parent'], depth+1) if g.get('parent') and depth < 8 else ({}, 64, 64)
        bones = dict(bones)
        for b in g.get('bones', []): bones[b['name']] = {**bones.get(b['name'], {}), **b}
        return bones, g.get('w') or w, g.get('h') or h

    def mesh(self, ident):
        d = self.clients.get(ALIAS.get(ident, ident))
        if not d: return None
        pick = lambda m: m.get('default') or next(iter(m.values()), '')
        path, gname = pick(d.get('textures', {})), pick(d.get('geometry', {}))
        png = self.root/f'{path}.png'
        if not path or not png.exists(): return None   # .tga textures can't be shown by a browser
        bones, W, H = self.resolve(gname); tex = 'bedrock/' + path.replace('textures/', '', 1); out = []
        flip = lambda r: [-r[0], -r[1], r[2]]
        for b in bones.values():
            if b.get('neverRender'): continue
            for c in b.get('cubes', []):
                (x,y,z), (w,hh,dp) = c['origin'], c['size']; i = c.get('inflate', b.get('inflate', 0))
                box = corners((-x-w-i, y-i, z-i), (-x+i, y+hh+i, z+dp+i))
                uv = c.get('uv', [0,0]); mirror = c.get('mirror', b.get('mirror', False))
                if isinstance(uv, list):
                    u, v = uv; fw, fh, fd = int(w), int(hh), int(dp)
                    rects = {'up': (u+fd,v,fw,fd), 'down': (u+fd+fw,v+fd,fw,-fd), 'east': (u,v+fd,fd,fh),
                             'north': (u+fd,v+fd,fw,fh), 'west': (u+fd+fw,v+fd,fd,fh), 'south': (u+2*fd+fw,v+fd,fw,fh)}
                    if mirror: rects['east'], rects['west'] = rects['west'], rects['east']
                else:
                    rects = {k: (*f['uv'], *f.get('uv_size', [0,0])) for k, f in uv.items()}
                for side, (u, v, du, dv) in rects.items():
                    u0, u1 = u/W, (u+du)/W; v0, v1 = v/H, (v+dv)/H
                    if mirror: u0, u1 = u1, u0
                    pts = box[side]
                    if c.get('rotation'):
                        p = c.get('pivot', [0,0,0]); pts = [rot(q, (-p[0],p[1],p[2]), flip(c['rotation'])) for q in pts]
                    bone, seen = b, set()
                    while bone and bone['name'] not in seen:
                        seen.add(bone['name']); p = bone.get('pivot', [0,0,0])
                        for key in ('bind_pose_rotation', 'rotation'):
                            if bone.get(key): pts = [rot(q, (-p[0],p[1],p[2]), flip(bone[key])) for q in pts]
                        bone = bones.get(bone.get('parent'))
                    out.append(quad(tex, 0, pts, [(u0,v0),(u1,v0),(u1,v1),(u0,v1)]))
        if out and tex not in self.used:
            dest = self.out/'tex'/f'{tex}.png'; dest.parent.mkdir(parents=True, exist_ok=True); shutil.copy(png, dest); self.used.add(tex)
        return out or None
