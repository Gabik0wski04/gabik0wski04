#!/usr/bin/env python3
"""Lista linii w aplikacji zapowiedzi = lista linii w aktualnym rozkładzie MPK.

* linia, której nie ma już w rozkładzie MPK -> znika z listy, jej numer (nagranie "Linia N") idzie do archiwum
* nowa linia w rozkładzie MPK -> dodana: warianty i geometria z GTFS (ZTP), "na żądanie" i strefy z danych MPK;
  numer linii wraca z archiwum, a zapowiedź liniowa (Linia N, Kierunek X) jest składana z nagrań, gdy są
Uruchamiane codziennie przez .github/workflows/rozklady.yml (przed sync_routes.py).
Użycie lokalne: python3 tools/sync_lines.py [--dry] [katalog_z_rozpakowanym_GTFS (A/ M/ T/)]"""
import collections, csv, io, json, math, os, re, subprocess, sys, unicodedata, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
DRY = '--dry' in sys.argv
LOCAL = next((a for a in sys.argv[1:] if os.path.isdir(a)), None)
ONLY = os.environ.get('ONLY_LINES')  # testing: rebuild only these (comma list), treating them as new

def clean(n): return re.sub(r'\s+', ' ', re.sub(r'[\u3164\u115f\u1160\u200b\u00a0]', ' ', n)).strip()
def base(n): return re.sub(r'\s+\d{2}$', '', re.sub(r'\s+NŻ$', '', clean(n))).strip()
def fold(n):
    f = ''.join(c for c in unicodedata.normalize('NFD', n.lower()) if unicodedata.category(c) != 'Mn')
    return re.sub(r'\s+', ' ', re.sub(r'\bsw(ietej|ietego|\.)\s*', 'sw ', f)).strip()
def numkey(x):
    m = re.match(r'\d+', x); return (int(m.group()) if m else 10**6, x)

D = json.load(open('data.json', encoding='utf-8'))
idx = json.load(open('rozklady/db/index.json', encoding='utf-8'))
folder = next((s['folder'] for s in idx['schedules'] if idx['current'] in (s['sid'], s['folder'])), idx['current'])
LJ = json.load(open(f'rozklady/db/{folder}/lines.json', encoding='utf-8'))
if LJ.get('partial'):
    sys.exit('rozkład niepełny – linie bez zmian')
def running(l):  # zawieszone linie (suspended) nie kursują
    try: return not json.load(open(f'rozklady/db/{folder}/l/{l}.json', encoding='utf-8'))['h'].get('suspended')
    except Exception: return True
MPK = {l: g for g in LJ['groups'] for l in g['lines'] if running(l)}
have = {l['name'] for l in D['lines']}
LISTED = {l for g in LJ['groups'] for l in g['lines']}
def still(l):  # zawieszona tylko na jakiś czas (ferie, święta)? kursuje w którymś rozkładzie z ostatnich 30 dni albo w przyszłym
    import datetime as dt
    lim = (dt.date.today() - dt.timedelta(30)).isoformat()
    for x in idx['schedules']:
        if (x.get('from') or '')[:10] < lim: continue
        try:
            if not json.load(open(f"rozklady/db/{x['folder']}/l/{l}.json", encoding='utf-8'))['h'].get('suspended'): return True
        except Exception: pass
    return False
# linia znika dopiero, gdy MPK jej nie wymienia albo jest zawieszona na stałe; chwilowe zawieszenie nie kasuje nagrań
gone = sorted([l for l in have - set(MPK) if l not in LISTED or not still(l)] if not ONLY else [], key=numkey)
new = sorted((set(MPK) - have) if not ONLY else ONLY.split(','), key=numkey)
print('rozkład', folder, '| znikają:', gone, '| nowe:', new)

# ---------- packs: appended audio ----------
PACK = {'k': None, 'buf': b''}
def add_audio(mp3):
    if PACK['k'] is None: PACK['k'] = D['npacks']
    off = len(PACK['buf']); PACK['buf'] += mp3
    return PACK['k'], [off, len(mp3)]
def clip(e, t):
    return open(f"packs/{e['k']:03d}.mp3", 'rb').read()[e[t][0]:sum(e[t])]

# ---------- gone lines ----------
# the whole line (routes, line announcements, map) stays available in archiwum-linii/ (tab Archiwum -> Trasy linii)
ARCH = 'archiwum-linii'
def fn(n): return re.sub(r'[^0-9A-Za-z_-]', '_', n)
def of(n): return [k for k in D['intros'] if re.split(r'[|@]', k)[0] == n]
def since(n):   # first timetable without this line (after the last one with it)
    last = None; S = sorted(idx['schedules'], key=lambda x: x.get('from') or '')
    for i, x in enumerate(S):
        try: L = json.load(open(f"rozklady/db/{x['folder']}/lines.json", encoding='utf-8'))
        except FileNotFoundError: continue
        if any(n in g['lines'] for g in L['groups']): last = i
    return S[last + 1]['folder'] if last is not None and last + 1 < len(S) else folder
def arch_index():
    out = []
    for f in sorted(os.listdir(ARCH)):
        if f == 'index.json' or f.endswith('.geo.json'): continue
        a = json.load(open(f'{ARCH}/{f}', encoding='utf-8')); l = a['line']
        out.append({'name': l['name'], 'type': l['type'], 'group': l['group'], 'since': a['since'], 'dirs': [r['head'] for r in l['dirs']]})
    out.sort(key=lambda x: numkey(x['name'])); json.dump(out, open(f'{ARCH}/index.json', 'w', encoding='utf-8'), ensure_ascii=False)
def archive_line(l, intros, geo, since_):
    os.makedirs(ARCH, exist_ok=True); l = {k: v for k, v in l.items() if k != 'off'}
    json.dump({'line': l, 'intros': intros, 'since': since_}, open(f"{ARCH}/{fn(l['name'])}.json", 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    if geo: json.dump(geo, open(f"{ARCH}/{fn(l['name'])}.geo.json", 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
for n in gone:
    if not DRY:
        g = f'geo/{fn(n)}.json'; geo = json.load(open(g, encoding='utf-8')) if os.path.exists(g) else None
        archive_line(next(l for l in D['lines'] if l['name'] == n), {k: D['intros'][k] for k in of(n)}, geo, since(n))
        if geo: os.remove(g)
    D['lines'] = [l for l in D['lines'] if l['name'] != n]
    for k in of(n): D['intros'].pop(k)
    if n in D.get('nums', {}):
        e = D['nums'].pop(n)
        D['archive'][f'Linia {n}'] = {'k': e['k'], 'p': e['a'], 'z': e['a'], 'n': f'numer linii, nie kursuje od {folder}'}
        if 'a0' in e: D['archive'][f'Linia {n}'].update(p0=e['a0'], z0=e['a0'])

# ---------- new lines ----------
def group_for(n, kind):
    v = int(re.match(r'\d+', n).group()) if re.match(r'\d+', n) else 0
    if kind == 'tram': return 'Tramwaje 6x' if 60 <= v < 70 else 'Tramwaje 7x' if 70 <= v < 80 else 'Tramwaje'
    if 200 <= v < 300: return 'Aglomeracyjne'
    if 300 <= v < 400: return 'Przyspieszone'
    if 400 <= v < 500: return 'Autobusy 4xx'
    if 500 <= v < 600: return 'Przyspieszone'
    if 600 <= v < 700: return 'Nocne'
    if 700 <= v < 800: return 'Zastępcze'
    if 900 <= v < 1000: return 'Nocne aglomeracyjne'
    return 'Autobusy miejskie'
def hav(a, b):
    R = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))

def simplify(pts, tol=4.0):
    if len(pts) < 3: return pts
    lat0 = math.radians(pts[0][0]); xy = [(p[1] * 111320 * math.cos(lat0), p[0] * 110540) for p in pts]
    keep = [False] * len(pts); keep[0] = keep[-1] = True; st = [(0, len(pts) - 1)]
    while st:
        i, j = st.pop(); (x1, y1), (x2, y2) = xy[i], xy[j]; dx, dy = x2 - x1, y2 - y1; L = math.hypot(dx, dy) or 1e-9
        best, bi = 0, -1
        for k in range(i + 1, j):
            d = abs(dy * (xy[k][0] - x1) - dx * (xy[k][1] - y1)) / L
            if d > best: best, bi = d, k
        if best > tol: keep[bi] = True; st += [(i, bi), (bi, j)]
    return [p for p, k in zip(pts, keep) if k]

def along(poly, cum, pt, s0):
    lat0 = math.radians(pt[0]); kx, ky = 111320 * math.cos(lat0), 110540; px, py = pt[1] * kx, pt[0] * ky
    best = (1e18, s0, 0.0)
    for i in range(s0, len(poly) - 1):
        ax, ay = poly[i][1] * kx, poly[i][0] * ky; bx, by = poly[i + 1][1] * kx, poly[i + 1][0] * ky
        dx, dy = bx - ax, by - ay; L2 = dx * dx + dy * dy or 1e-9
        u = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2)); dd = (ax + u * dx - px) ** 2 + (ay + u * dy - py) ** 2
        if dd < best[0]: best = (dd, i, u)
        if best[0] < 400 and i > best[1] + 40: break
    _, i, u = best
    return cum[i] + u * (cum[i + 1] - cum[i]), i

def gtfs_feeds():
    for k in 'TAM':
        if LOCAL:
            p = os.path.join(LOCAL, k)
            if os.path.isdir(p): yield k, (lambda f, p=p: open(os.path.join(p, f), encoding='utf-8-sig'))
            continue
        try:
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(f'https://gtfs.ztp.krakow.pl/GTFS_KRK_{k}.zip', timeout=180).read()))
            yield k, (lambda f, z=z: io.TextIOWrapper(z.open(f), 'utf-8-sig'))
        except Exception as e:
            print('GTFS', k, 'niedostępny:', e)

AUDIO = {}
def a_load(b):
    import numpy as np
    return np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', '-', '-ac', '1', '-ar', '44100', '-f', 's16le', '-'],
                                         input=b, capture_output=True).stdout, dtype=np.int16).astype('float32') / 32768
def compose_intro(num_mp3, head_mp3):
    import numpy as np
    sp = {x['name']: x['f'] for x in json.load(open('special/list.json', encoding='utf-8'))}
    parts = [a_load(open(sp['Linia'], 'rb').read()), a_load(num_mp3), a_load(open(sp['Kierunek'], 'rb').read()), a_load(head_mp3)]
    out = [np.zeros(int(.15 * 44100), 'float32')]
    for i, x in enumerate(parts):
        m = np.abs(x) > 0.015
        if m.any(): x = x[max(0, np.argmax(m) - 441): len(x) - np.argmax(m[::-1]) + 2205]
        s = x[np.abs(x) > 0.01]; r = float(np.sqrt(np.mean(s ** 2))) if len(s) else 0
        if r: x = x * min(10 ** (-22.5 / 20) / r, 0.97 / (np.abs(x).max() or 1))
        out.append(x); out.append(np.zeros(int([.25, .85, .8, .4][i] * 44100), 'float32'))
    pcm = (np.clip(np.concatenate(out), -1, 1) * 32767).astype(np.int16).tobytes()
    return subprocess.run(['ffmpeg', '-v', 'error', '-f', 's16le', '-ar', '44100', '-ac', '1', '-i', '-', '-c:a', 'libmp3lame', '-b:a', '96k',
                           '-write_xing', '0', '-id3v2_version', '0', '-f', 'mp3', '-'], input=pcm, capture_output=True).stdout

# majority zone char of every stop name in the existing data
ZC = collections.defaultdict(collections.Counter)
for l in D['lines']:
    for dr in l['dirs']:
        for v in dr['variants']:
            for s, z in zip(v['stops'], v.get('zone') or ''): ZC[s][z] += 1

added, nointro = [], []
if new:
    want = set(new); pats = {}
    for fk, op in gtfs_feeds():
        routes = {r['route_id']: r for r in csv.DictReader(op('routes.txt')) if r['route_short_name'] in want}
        if not routes: continue
        trips = {r['trip_id']: r for r in csv.DictReader(op('trips.txt')) if r['route_id'] in routes}
        stops = {r['stop_id']: (clean(r['stop_name']), float(r['stop_lat']), float(r['stop_lon'])) for r in csv.DictReader(op('stops.txt'))}
        seq = collections.defaultdict(list)
        for r in csv.DictReader(op('stop_times.txt')):
            if r['trip_id'] in trips: seq[r['trip_id']].append((int(r['stop_sequence']), r['stop_id']))
        shp_need = {t['shape_id'] for t in trips.values() if t.get('shape_id')}
        shapes = collections.defaultdict(list)
        for r in csv.DictReader(op('shapes.txt')):
            if r['shape_id'] in shp_need: shapes[r['shape_id']].append((int(r['shape_pt_sequence']), float(r['shape_pt_lat']), float(r['shape_pt_lon'])))
        for tid, s in seq.items():
            t = trips[tid]; ln = routes[t['route_id']]['route_short_name']; s.sort(); nn, xy = [], []
            for _, sid in s:
                n, la, lo = stops[sid]
                if nn and nn[-1] == n: continue
                nn.append(n); xy.append((la, lo))
            key = (ln, t.get('direction_id') or '0', tuple(nn))
            P = pats.setdefault(key, {'trips': 0, 'shape': None, 'xy': xy, 'type': 'tram' if fk == 'T' else 'bus'})
            P['trips'] += 1
            if P['shape'] is None and len(shapes.get(t.get('shape_id'), [])) > 1:
                P['shape'] = [(a, b) for _, a, b in sorted(shapes[t['shape_id']])]
    for ln in new:
        mine = {k: v for k, v in pats.items() if k[0] == ln}
        if not mine:
            print('linia', ln, ': brak w GTFS – pomijam'); continue
        # on-demand flags from MPK (by stop name)
        req = {}
        try:
            M = json.load(open(f'rozklady/db/{folder}/l/{ln}.json', encoding='utf-8'))
            for g in M.get('vg', {}).values():
                for e in g['el']:
                    if e[0] == 'Stop': req.setdefault(fold(base(e[2])), 1 if e[3] else 0)
        except FileNotFoundError: pass
        dirs, geo, kind = [], {}, None
        for di in sorted({k[1] for k in mine}):
            vs = sorted([(v['trips'], k[2], v) for k, v in mine.items() if k[1] == di], key=lambda x: -x[0])
            top = vs[0][0]; vs = [x for x in vs if x[0] >= max(2, top * 0.1)][:4]
            dd = str(len(dirs)); head = vs[0][1][-1]; var = []
            for vi, (tr, names, P) in enumerate(vs):
                kind = P['type']; z = []
                for s in names: z.append(ZC[s].most_common(1)[0][0] if ZC[s] else (z[-1] if z else '1'))
                var.append({'stops': list(names), 'req': [req.get(fold(s), 0) for s in names], 'trips': tr, 'head': names[-1], 'zone': ''.join(z)})
                if P['shape']:
                    poly = simplify(P['shape']); cum = [0.0]
                    for a, b in zip(poly, poly[1:]): cum.append(cum[-1] + hav(a, b))
                    st, sg = [], 0
                    for c in P['xy']:
                        dist, sg = along(poly, cum, c, sg); st.append([round(c[0], 5), round(c[1], 5), round(dist)])
                    geo[f'{dd}/{vi}'] = {'p': [[round(a, 5), round(b, 5)] for a, b in poly], 's': st, 'len': round(cum[-1])}
            dirs.append({'dir': dd, 'head': head, 'variants': var})
        D['lines'] = [l for l in D['lines'] if l['name'] != ln]
        D['lines'].append({'name': ln, 'type': kind, 'group': group_for(ln, kind), 'dirs': dirs})
        if not DRY and geo:
            json.dump(geo, open(f"geo/{re.sub(r'[^0-9A-Za-z_-]', '_', ln)}.json", 'w', encoding='utf-8'), separators=(',', ':'))
        added.append(ln)
        # a line that comes back: its own recorded announcements return, and it leaves the archive of lines
        back = {}; af = f'{ARCH}/{fn(ln)}.json'
        if os.path.exists(af):
            A = json.load(open(af, encoding='utf-8')); hd = {r['dir']: r['head'] for r in A['line']['dirs']}
            back = {fold(hd[k.split('|')[1]] if '|' in k else k.split('@')[1]): e for k, e in A['intros'].items()}
            if not DRY: [os.remove(x) for x in (af, af[:-5] + '.geo.json') if os.path.exists(x)]
        # line number: back from the archive
        if ln not in D.get('nums', {}) and f'Linia {ln}' in D['archive']:
            e = D['archive'].pop(f'Linia {ln}'); D.setdefault('nums', {})[ln] = {'k': e['k'], 'a': e['p'], **({'a0': e['p0']} if 'p0' in e else {})}
        # line intro: Linia N, Kierunek <head>
        for dr in dirs:
            if fold(dr['head']) in back: D['intros'][f"{ln}|{dr['dir']}"] = back[fold(dr['head'])]
        if ln in D.get('nums', {}):
            for dr in dirs:
                if f"{ln}|{dr['dir']}" in D['intros']: continue
                h = D['stops'].get(dr['head']) or D['archive'].get(dr['head'])
                if not h: nointro.append(f"{ln} → {dr['head']}"); continue
                try:
                    k, a = add_audio(compose_intro(clip(D['nums'][ln], 'a'), clip(h, 'p')))
                    D['intros'][f"{ln}|{dr['dir']}"] = {'k': k, 'a': a}
                except Exception as e: print('zapowiedź liniowa', ln, e); nointro.append(ln)
        else:
            nointro.append(ln)
    order = {g: i for i, g in enumerate(dict.fromkeys(l['group'] for l in D['lines']))}
    D['lines'].sort(key=lambda l: (order.get(l['group'], 99), numkey(l['name'])))

print('dodane:', added, '| bez zapowiedzi liniowej:', nointro)
if (gone or added) and not DRY:
    if os.path.isdir(ARCH): arch_index()
    if PACK['buf']:
        open(f"packs/{PACK['k']:03d}.mp3", 'wb').write(PACK['buf']); D['npacks'] = PACK['k'] + 1
    json.dump(D, open('data.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
