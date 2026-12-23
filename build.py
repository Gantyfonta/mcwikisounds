#!/usr/bin/env python3
"""Usage: python build.py <java assets> [outdir] [bedrock-samples zip]   then open outdir/index.html"""
import sys, json, shutil, zipfile, tempfile, re, base64
from pathlib import Path
from mesh3d import java_mesh, Bedrock

src = Path(sys.argv[1]); out = Path(sys.argv[2] if len(sys.argv) > 2 else 'mcwiki')
if src.is_file():
    tmp = tempfile.mkdtemp(); zipfile.ZipFile(src).extractall(tmp); src = Path(tmp)
A = next(p.parent for p in src.rglob('sounds.json') if p.parent.name == 'minecraft')
load = lambda p: json.loads(p.read_text(encoding='utf-8'))
lang, sounds = load(A/'lang/en_us.json'), load(A/'sounds.json')
strip = lambda s: s.split(':')[-1]
used_tex, used_snd = set(), set()

def tex(name):
    name = strip(name)
    if not (A/'textures'/f'{name}.png').exists(): return None
    used_tex.add(name); return name

def model(name):
    t, el = {}, None
    while name:
        p = A/'models'/f'{strip(name)}.json'
        if not p.exists(): break
        m = load(p)
        for k, v in m.get('textures', {}).items():
            t.setdefault(k, v.get('sprite') if isinstance(v, dict) else v)
        el = el or m.get('elements'); name = m.get('parent')
    def get(v):
        for _ in range(9):
            if v and v.startswith('#'): v = t.get(v[1:])
        return tex(v) if v else None
    return t, el, get

def find_model(o):
    if isinstance(o, dict):
        if isinstance(o.get('model'), str): return o['model']
        if isinstance(o.get('base'), str): return o['base']
        for k in ('fallback', 'on_false', 'model', 'models', 'entries', 'cases', 'on_true'):
            r = find_model(o.get(k))
            if r: return r
    if isinstance(o, list):
        for x in o:
            r = find_model(x)
            if r: return r

def mesh_of(name):
    t, el, get = model(name)
    return java_mesh(el or [], get)

def placed(ident):
    """The block as it sits in the world, from its blockstate."""
    p = A/'blockstates'/f'{ident}.json'
    if not p.exists(): return []
    s = load(p); first = lambda v: v[0] if isinstance(v, list) else v
    if 'variants' in s: parts = [first(s['variants'].get('') or next(iter(s['variants'].values())))]
    else:
        m = s.get('multipart', []); parts = [first(x['apply']) for x in m if 'when' not in x] or [first(x['apply']) for x in m[:1]]
    return [q for x in parts if 'model' in x for q in mesh_of(x['model'])]

def art(ident):
    item = A/'items'/f'{ident}.json'; state = A/'blockstates'/f'{ident}.json'
    name = find_model(load(item)) if item.exists() else None
    if not name and state.exists():
        s = load(state)
        name = find_model(list(s['variants'].values()) if 'variants' in s else [p['apply'] for p in s.get('multipart', [])])
    if not name: return {}
    t, el, get = model(name)
    layers = [x for x in (get(t.get(f'layer{i}')) for i in range(5)) if x]
    if layers: return {'flat': layers}
    mesh = placed(ident) or java_mesh(el or [], get)
    faces = []
    if el and not any(e.get('rotation', {}).get('angle') for e in el):
        for e in sorted(el, key=lambda e: -e['from'][0]-e['to'][0]-e['from'][2]-e['to'][2]+e['from'][1]+e['to'][1]):
            (a,b,c), (d,f,g) = e['from'], e['to']
            X0, X1, Z0, Z1 = 16-d, 16-a, 16-g, 16-c
            for side, pts, uv, shade in (
                ('north', [(X0,f,Z1),(X1,f,Z1),(X0,b,Z1)], [16-d,16-f,16-a,16-b], .2),
                ('west',  [(X1,f,Z1),(X1,f,Z0),(X1,b,Z1)], [c,16-f,g,16-b], .4),
                ('up',    [(X1,f,Z1),(X0,f,Z1),(X1,f,Z0)], [a,c,d,g], 0)):
                face = e.get('faces', {}).get(side)
                img = face and get(face.get('texture'))
                if img: faces.append([img, face.get('uv', uv), pts, shade, int('tintindex' in face)])
    if faces: return {'faces': faces, 'mesh': mesh}
    first = next((x for x in map(get, t.values()) if x), None)
    return {'flat': [first], **({'mesh': mesh} if mesh else {})} if first else ({'mesh': mesh} if mesh else {})

def files(event, seen=()):
    res = []
    for s in sounds.get(event, {}).get('sounds', []):
        s = {'name': s} if isinstance(s, str) else s
        n = strip(s['name'])
        if s.get('type') == 'event':
            if n not in seen: res += files(n, seen + (event,))
        elif (A/'sounds'/f'{n}.ogg').exists(): used_snd.add(n); res.append(n)
    return res

events = lambda prefix: [[e, f] for e in sounds if e.startswith(prefix) and (f := files(e))]
sets = {p.stem: load(p) for p in (A.parents[1]/'data/minecraft/block_sound_set').glob('[!_]*.json')}

def block_sounds(i):
    own = events(f'block.{i}.')
    if own: return own, ''
    # The files don't say which sound set a block uses, so match on the name.
    hit = max((k for k in sets if k in i), key=len, default=None)
    if not hit:
        hit = ('wood' if re.search('oak|spruce|birch|jungle|acacia|mangrove|cherry|poplar|planks|log', i)
               else 'wool' if re.search('wool|carpet', i) else 'grass' if re.search('grass|flower|sapling|leaves', i) else 'stone')
    s = sets.get(hit, {}); res = []
    for k, v in s.items():
        if k.endswith('_sound'):
            e = strip(v if isinstance(v, str) else v['sound_id'])
            if files(e): res.append([e, files(e)])
    return res, f'Guessed from the block name (the “{hit}” sound set). The game files don’t record this link.'

entries = []
blocks = sorted(p.stem for p in (A/'blockstates').glob('[!_]*.json'))
for i in blocks:
    snd, note = block_sounds(i)
    entries.append(dict(id=i, cat='Blocks', name=lang.get(f'block.minecraft.{i}', i.replace('_', ' ').capitalize()), snd=snd, note=note, **art(i)))
for i in sorted(p.stem for p in (A/'items').glob('[!_]*.json')):
    if i in blocks: continue
    entries.append(dict(id=i, cat='Items', name=lang.get(f'item.minecraft.{i}', i.replace('_', ' ').capitalize()), snd=events(f'item.{i}.'), **art(i)))
shutil.rmtree(out/'tex', ignore_errors=True)
bedrock = Bedrock(sys.argv[3], out) if len(sys.argv) > 3 else None
E = A/'textures/entity'
for k, name in lang.items():
    m = re.fullmatch(r'entity\.minecraft\.([a-z0-9_]+)', k)
    if not m: continue
    i = m[1]
    skins = sorted((E/i).rglob('*.png')) + sorted(E.glob(f'{i}.png'))
    if not skins: skins = sorted(E.glob(f'*/{i}*.png'))
    egg = art(f'{i}_spawn_egg') or art(i)
    sk = [x for x in (tex(p.relative_to(A/'textures').with_suffix('').as_posix()) for p in skins) if x]
    pic = {k: v for k, v in (egg or ({'flat': sk[:1]} if sk else {})).items() if k != 'mesh'}
    mesh = bedrock.mesh(i) if bedrock else None
    entries.append(dict(id=i, cat='Entities', name=name, snd=events(f'entity.{i}.'), skins=sk, mesh=mesh, **pic))

for folder, names, ext, to in (('textures', used_tex, '.png', 'tex'), ('sounds', used_snd, '.ogg', 'sounds')):
    for n in names:
        d = out/to/(n+ext); d.parent.mkdir(parents=True, exist_ok=True); shutil.copy(A/folder/(n+ext), d)
subs = {e: lang.get(v.get('subtitle', ''), '') for e, v in sounds.items()}
names = {q[0] for e in entries for q in e.get('mesh') or []} | {n for e in entries if e['cat'] == 'Items' for n in e.get('flat', [])}
uris = {n: 'data:image/png;base64,' + base64.b64encode((out/'tex'/f'{n}.png').read_bytes()).decode() for n in names}
(out/'data.js').write_text('const TEX=' + json.dumps(uris) + ';const DATA=' + json.dumps(entries, separators=(',', ':')) + ';const SUBS=' + json.dumps(subs) + ';', encoding='utf-8')
for page in ('index.html', 'play.html'): shutil.copy(Path(__file__).with_name(page), out/page)
(out/'.nojekyll').touch()
print('entities with 3D geometry:', sum(bool(e.get('mesh')) for e in entries if e['cat'] == 'Entities'))
c = lambda k: sum(e['cat'] == k for e in entries)
print({k: c(k) for k in ('Blocks', 'Items', 'Entities')}, 'sounds:', len(used_snd),
      'no picture:', sum('flat' not in e and 'faces' not in e for e in entries),
      'silent entities:', sum(e['cat'] == 'Entities' and not e['snd'] for e in entries))
