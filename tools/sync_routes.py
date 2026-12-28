#!/usr/bin/env python3
"""Trasy w aplikacji zapowiedzi (data.json + geo/<linia>.json) = aktualny rozkład ze strony MPK.

Dla KAŻDEJ linii, przy każdym uruchomieniu:
* główna trasa każdego kierunku (przystanki, kolejność, KOŃCÓWKI, na żądanie) jest brana z rozklady/db/<data>/l/<linia>.json,
* warianty (kursy skrócone itp.) z aktualnego GTFS ZTP, tylko jeśli GTFS ma tę samą główną trasę co MPK,
* gdy trasa się zmieniła, linia na mapie jest brana z GTFS (awaryjnie: składana z odcinków już znanych),
* zapowiedź liniowa "Linia N, Kierunek X" jest składana od nowa, gdy zmienił się kierunek,
* przystanki nieużywane idą do archiwum, a używane wracają z archiwum.
Trasy z rozkładów, które dopiero wejdą w życie (przełącznik daty na stronie), liczy tools/sync_future.py:
uruchamia ten skrypt z AS=<data rozkładu>; wtedy nic nie zmienia się w data.json, a różnice idą do trasy/<data>/.
Użycie lokalne: python3 tools/sync_routes.py [--dry] [katalog z rozpakowanym GTFS: A/ T/ M/]"""
import collections, csv, difflib, glob, io, itertools, json, math, os, re, subprocess, sys, unicodedata, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
DRY = '--dry' in sys.argv
LOCAL = next((a for a in sys.argv[1:] if os.path.isdir(a)), None)

def clean(n): return re.sub(r'\s+', ' ', re.sub(r'[\u3164\u115f\u1160\u200b\u00a0]', ' ', n)).strip()
def base(n): return re.sub(r'\s+\d{2}$', '', re.sub(r'\s+NŻ$', '', clean(n))).strip()
def fold(n):
    f = ''.join(c for c in unicodedata.normalize('NFD', n.lower()) if unicodedata.category(c) != 'Mn')
    return re.sub(r'\s+', ' ', re.sub(r'\bsw(ietej|ietego|\.)\s*', 'sw ', f)).strip()
def fseq(names):          # folded names, neighbours with the same name (platforms of one stop) once
    return tuple(k for k, _ in itertools.groupby(fold(n) for n in names))
def gfile(ln): return f"geo/{re.sub(r'[^0-9A-Za-z_-]', '_', ln)}.json"

idx = json.load(open('rozklady/db/index.json', encoding='utf-8'))
AS = os.environ.get('AS')            # a future timetable: write only the differences to trasy/<AS>/
SCH = next((s for s in idx['schedules'] if (AS or idx['current']) in (s['sid'], s['folder'])), None)
folder = SCH['folder'] if SCH else idx['current']
print('rozkład:', folder)
# Emergency mode: a newer MPK timetable is already in force, but the MPK server has not let us download all of it yet.
# Then lines downloaded so far come from it, and for the others the city's GTFS says which routes run (and whether the line runs).
def _fd(x): return tuple(int(q) for q in reversed(x.split('.')))
import datetime as _d0
NEWF = None
if not AS:
    _t = _d0.date.today(); c = [x for x in os.listdir('rozklady/db') if re.fullmatch(r'\d+\.\d+\.\d{4}', x) and os.path.exists(f'rozklady/db/{x}/lines.json') and _fd(folder) < _fd(x) <= (_t.year, _t.month, _t.day)]
    NEWF = max(c, key=_fd) if c else None
def lfile(ln):
    n = f'rozklady/db/{NEWF}/l/{ln}.json'
    return n if NEWF and os.path.exists(n) else f'rozklady/db/{folder}/l/{ln}.json'
def from_gtfs(ln): return bool(NEWF) and not os.path.exists(f'rozklady/db/{NEWF}/l/{ln}.json')
D = json.load(open('data.json', encoding='utf-8'))
if AS:
    import copy; BASE = copy.deepcopy(D); GEOOUT = {}
    LJ = json.load(open(f'rozklady/db/{folder}/lines.json', encoding='utf-8')); run = set()
    kind = {l: g['kind'] for g in LJ['groups'] for l in g['lines']}
    for l in kind:
        try: M = json.load(open(f'rozklady/db/{folder}/l/{l}.json', encoding='utf-8'))
        except FileNotFoundError: continue
        if not M['h'].get('suspended') and M.get('vg'): run.add(l)
    GONE = sorted(l['name'] for l in D['lines'] if l['name'] not in kind)
    D['lines'] = [l for l in D['lines'] if l['name'] in kind]
    src = open('tools/sync_lines.py', encoding='utf-8').read(); exec(src[src.index('def group_for'):src.index('def hav')])
    for l in sorted(run - {l['name'] for l in BASE['lines']}):       # lines that do not run yet
        k = 'tram' if kind[l] == 'tramLines' else 'bus'; D['lines'].append({'name': l, 'type': k, 'group': group_for(l, k), 'dirs': []})
        a = D['archive'].get(f'Linia {l}')
        if a and l not in D['nums']: D['nums'][l] = {'k': a['k'], 'a': a['p']}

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


def despur(pts):          # no "there and back" spurs towards a stop pole
    out = [tuple(p) for p in pts]; i = 1
    while 0 < i < len(out) - 1:
        a, b, c = out[i - 1], out[i], out[i + 1]
        if hav(a, c) < 12 and hav(a, b) < 80 and hav(b, c) < 80: del out[i]; i = max(1, i - 1)
        else: i += 1
    return out

def passes(poly, cum, pt, lo, hi):      # distances (along the route) where it passes close to pt, between lo and hi
    k = math.cos(math.radians(pt[0])) * 111320; r = []
    for i in range(len(poly) - 1):
        ax, ay = (poly[i][1] - pt[1]) * k, (poly[i][0] - pt[0]) * 110540; dx, dy = (poly[i + 1][1] - poly[i][1]) * k, (poly[i + 1][0] - poly[i][0]) * 110540
        u = max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy or 1e-9))); c = cum[i] + u * (cum[i + 1] - cum[i])
        if lo <= c <= hi: r.append((c, math.hypot(ax + u * dx, ay + u * dy)))
    m = min((d for _, d in r), default=0); return [c for c, d in r if d <= max(m + 20, 25)]
def cumd(poly):
    c = [0.0]
    for a, b in zip(poly, poly[1:]): c.append(c[-1] + hav(a, b))
    return c
def cutpoly(poly, cum, lo, hi):
    def at(x):
        for i in range(len(poly) - 1):
            if cum[i + 1] >= x and cum[i + 1] > cum[i]: u = max(0, (x - cum[i]) / (cum[i + 1] - cum[i])); return (poly[i][0] + u * (poly[i + 1][0] - poly[i][0]), poly[i][1] + u * (poly[i + 1][1] - poly[i][1]))
        return tuple(poly[-1])
    return [at(lo)] + [tuple(p) for p, c in zip(poly, cum) if lo + 1 < c < hi - 1] + [at(hi)]
def make_geo(shape, xy):
    poly = simplify(despur(shape)); cum = cumd(poly)
    def marks():
        st, sg = [], 0
        for c in xy: dist, sg = along(poly, cum, c, sg); st.append(dist)
        return st
    st = marks()                      # cut the turning loops before the first and after the last stop
    lo = max(passes(poly, cum, xy[0], 0, max(st[1] - 60, 0)) or [st[0]]); prev = st[-2] if len(st) > 2 else lo
    hi = min(passes(poly, cum, xy[-1], prev + 60, cum[-1]) or [st[-1]])
    if hi - lo > 100: poly = cutpoly(poly, cum, lo, hi); cum = cumd(poly); st = marks()
    for i in range(1, len(st)): st[i] = max(st[i], st[i - 1])
    return {'p': [[round(a, 5), round(b, 5)] for a, b in poly], 's': [[round(c[0], 5), round(c[1], 5), round(x)] for c, x in zip(xy, st)], 'len': round(cum[-1])}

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


def off(ln):               # suspended in this timetable (e.g. at Christmas): stays in the app, marked as not running
    if from_gtfs(ln): return not any(q['live'] for q in PAT.get(ln, {}).values())
    try: return bool(json.load(open(lfile(ln), encoding='utf-8'))['h'].get('suspended'))
    except FileNotFoundError: return False
# ---------- current MPK timetable: main route of every direction ----------
def mpk_routes(ln):
    if from_gtfs(ln): return gtfs_mains(ln)
    f = lfile(ln)
    if not os.path.exists(f): return None
    M = json.load(open(f, encoding='utf-8')); out = []
    for v in M['variants']:
        vid = v['header']['id']; g = M.get('vg', {}).get(vid)
        if v.get('parentId') is not None or not g: continue
        seq = []
        for e in g['el']:
            if e[0] == 'Stop' and (e[4] or {}).get(vid) is not None:
                b = base(e[2])
                if not seq or fold(seq[-1][0]) != fold(b): seq.append((b, 1 if e[3] else 0))
        if len(seq) >= 2: out.append(seq)
    return out

# Main route of every direction from GTFS. Its direction ids are unreliable (often the same both ways), so every running
# pattern goes to the most similar direction shown so far. The route shown so far stays while it still runs; otherwise the
# most frequent one replaces it. A direction with nothing running this week stays as it was.
def gtfs_mains(ln):
    L = next(l for l in D['lines'] if l['name'] == ln); rq = {}
    for l in [L] + D['lines']:
        for dr in l['dirs']:
            for v in dr['variants']:
                for n, q in zip(v['stops'], v.get('req') or []): rq.setdefault(fold(n), q)
    olds = [fseq(dr['variants'][0]['stops']) for dr in L['dirs'] if dr['variants']]; live = [(f, q) for f, q in PAT.get(ln, {}).items() if q['live']]
    if not olds or not live: return None
    def order(f, o):               # share of f's neighbouring stops that come in the same order in o
        at = {n: i for i, n in enumerate(o)}; c = [at[n] for n in f if n in at]
        return sum(1 if y > x else -1 for x, y in zip(c, c[1:])) / max(len(f), 1)
    G = collections.defaultdict(list)
    for f, q in live: G[max(range(len(olds)), key=lambda i: (order(f, olds[i]), difflib.SequenceMatcher(None, f, olds[i], autojunk=False).ratio()))].append((f, q))
    out = []
    for i, o in enumerate(olds):
        g = dict(G.get(i, []))
        if g and o not in g:
            q = max(g.values(), key=lambda x: x['live']); NEWMAIN.append(f"{ln}: {q['names'][0]} → {q['names'][-1]}"); names = q['names']
        else: names = L['dirs'][i]['variants'][0]['stops']
        out.append([(n, rq.get(fold(n), 0)) for j, n in enumerate(names) if not j or fold(names[j - 1]) != fold(n)])
    return out
NEWMAIN = []

# ---------- current GTFS: stop patterns with shapes ----------
LN = {l['name'] for l in D['lines']}
PAT = collections.defaultdict(dict)          # line -> {folded pattern: {...}}
# The feed also holds services that start later (or have ended). A route may appear in the app only from the day it
# really runs: "live" = runs on a day of the timetable in force now (up to the next timetable), "ahead" = only later.
import datetime as _dt
TODAY = max(_dt.date.today(), _dt.date.fromisoformat(SCH['from'][:10])) if AS else _dt.date.today(); _next = sorted(x['from'][:10] for x in idx['schedules'] if SCH and x.get('from') and x['from'] > SCH['from'])
UNTIL = _dt.date.fromisoformat(_next[0]) if _next else None
if NEWF and not UNTIL: UNTIL = TODAY + _dt.timedelta(7)          # emergency mode: what runs within the next week
TODAY = min(TODAY, UNTIL - _dt.timedelta(1)) if UNTIL else TODAY
def services(op):
    live, ahead = set(), set(); wk = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    def put(sid, d):
        if d >= TODAY: (live if UNTIL is None or d < UNTIL else ahead).add(sid)
    off = set(); day = lambda q: _dt.date(int(q[:4]), int(q[4:6]), int(q[6:8]))
    try: cd = list(csv.DictReader(op('calendar_dates.txt')))
    except (KeyError, FileNotFoundError): cd = []
    for r in cd:
        if r['exception_type'] == '1': put(r['service_id'], day(r['date']))
        else: off.add((r['service_id'], r['date']))
    for r in csv.DictReader(op('calendar.txt')):
        if not any(r[w] == '1' for w in wk): continue
        a, b = max(day(r['start_date']), TODAY), min(day(r['end_date']), TODAY + _dt.timedelta(60))
        while a <= b:
            if r[wk[a.weekday()]] == '1' and (r['service_id'], a.strftime('%Y%m%d')) not in off: put(r['service_id'], a)
            a += _dt.timedelta(1)
    return live, ahead - live
print('obowiązuje do:', UNTIL or 'odwołania')
GXY = {}
for fk, op in gtfs_feeds():
    routes = {r['route_id']: r['route_short_name'] for r in csv.DictReader(op('routes.txt')) if r['route_short_name'] in LN}
    live, ahead = services(op)
    trips = {r['trip_id']: r for r in csv.DictReader(op('trips.txt')) if r['route_id'] in routes and (r['service_id'] in live or r['service_id'] in ahead)}
    stops = {r['stop_id']: (clean(r['stop_name']), float(r['stop_lat']), float(r['stop_lon'])) for r in csv.DictReader(op('stops.txt'))}
    for n, la, lo in stops.values(): GXY.setdefault(fold(n), (la, lo))
    seq = collections.defaultdict(list)
    for r in csv.DictReader(op('stop_times.txt')):
        if r['trip_id'] in trips: seq[r['trip_id']].append((int(r['stop_sequence']), r['stop_id']))
    pat = {}
    for tid, s in seq.items():
        s.sort(); t = trips[tid]; k = (routes[t['route_id']], tuple(x for _, x in s)); p = pat.setdefault(k, {'n': 0, 'live': 0, 'svc': collections.Counter(), 'shape': None, 'dir': t.get('direction_id') or '0'}); lv = t['service_id'] in live
        p['n'] += 1
        if p['shape'] is None or (lv and not p['live']): p['shape'] = t.get('shape_id')
        p['live'] += lv; p['svc'][t['service_id']] += 1
    need = {p['shape'] for p in pat.values()}; shapes = collections.defaultdict(list)
    for r in csv.DictReader(op('shapes.txt')):
        if r['shape_id'] in need: shapes[r['shape_id']].append((int(r['shape_pt_sequence']), float(r['shape_pt_lat']), float(r['shape_pt_lon'])))
    for (ln, ids), p in pat.items():
        # The same name twice in a row = the vehicle stops at two platforms of one stop (e.g. 140 at Nowy Kleparz): both stay.
        # Only on a tram's own loop at the start / end of the route the stop counts once.
        names, xy, pid = [], [], None
        for j, i in enumerate(ids):
            n, la, lo = stops[i]
            if names and fold(names[-1]) == fold(n) and (i == pid or (fk == 'T' and j in (1, len(ids) - 1))): continue
            names.append(n); xy.append((la, lo)); pid = i
        if len(fseq(names)) < 2: continue
        q = PAT[ln].setdefault(fseq(names), {'names': names, 'xy': xy, 'n': 0, 'live': 0, 'svc': collections.Counter(), 'best': 0, 'shape': None, 'dir': p['dir']})
        q['n'] += p['n']; q['live'] += p['live']; q['svc'].update(p['svc']); w = p['live'] * 10000 + p['n']; sh = [(a, b) for _, a, b in sorted(shapes.get(p['shape'], []))]
        if len(sh) > 1 and w > q['best']: q.update(best=w, shape=sh, xy=xy, names=names)
print('GTFS: linii', len(PAT))
if NEWF and len(PAT) < 150: NEWF = None; print('GTFS niepełny – bez trybu awaryjnego')
if NEWF: print('TRYB AWARYJNY: rozkład', NEWF, 'jeszcze niepełny – z MPK', sum(not from_gtfs(l) for l in LN), 'linii, reszta z GTFS')

# ---------- fallback geometry: legs between two neighbouring stops known from any line ----------
LEG = None
def legs():
    global LEG
    if LEG is not None: return LEG
    LEG = {}
    for l in D['lines']:
        if not os.path.exists(gfile(l['name'])): continue
        G = json.load(open(gfile(l['name']), encoding='utf-8'))
        for dr in l['dirs']:
            for vi, v in enumerate(dr['variants']):
                g = G.get(f"{dr['dir']}/{vi}")
                if not g or len(g['s']) != len(v['stops']): continue
                cum = [0.0]
                for a, b in zip(g['p'], g['p'][1:]): cum.append(cum[-1] + hav(a, b))
                for i in range(len(v['stops']) - 1):
                    k = (fold(v['stops'][i]), fold(v['stops'][i + 1]))
                    if k[0] == k[1] or k in LEG: continue
                    a, b = g['s'][i], g['s'][i + 1]
                    LEG[k] = [tuple(a[:2])] + [tuple(p[:2]) for p, c in zip(g['p'], cum) if a[2] < c < b[2]] + [tuple(b[:2])]
    return LEG
def stitch(names):
    L = legs(); fn = [fold(n) for n in names]; shape, xy, miss = [], [], []
    for a, b in zip(fn, fn[1:]):
        leg = L.get((a, b)) or (L[(b, a)][::-1] if (b, a) in L else None)
        if leg is None:
            if a not in GXY or b not in GXY: return None
            leg = [GXY[a], GXY[b]]; miss.append(f'{a}–{b}')
        shape += leg if not shape else leg[1:]; xy.append(leg[0])
    xy.append(leg[-1])
    if miss: print('   odcinki w linii prostej:', ', '.join(miss))
    return make_geo(shape, xy)

def far(a, b, lim=90, run=300):      # does route a leave route b by >lim m on a stretch longer than run m?
    import numpy as np
    k = math.cos(math.radians(a[0][0])) * 111320; A, B = (np.array([(p[1] * k, p[0] * 110540) for p in q]) for q in (a, b))
    seg = np.diff(A, axis=0); d = np.hypot(*seg.T); pts = np.vstack([A[i] + seg[i] * np.arange(0, 1, 25 / max(d[i], 25))[:, None] for i in range(len(seg))])
    P, Q = B[:-1], np.diff(B, axis=0); L2 = np.maximum((Q ** 2).sum(1), 1e-6); cur = mx = 0
    for x in pts:
        t = np.clip(((x - P) * Q).sum(1) / L2, 0, 1); dd = np.sqrt((((P + Q * t[:, None]) - x) ** 2).sum(1).min())
        cur = cur + 25 if dd > lim else 0; mx = max(mx, cur)
    return mx > run
def inner(g):                        # the part between the first and the last stop
    c = [0.0]
    for a, b in zip(g['p'], g['p'][1:]): c.append(c[-1] + hav(a, b))
    q = [p for p, x in zip(g['p'], c) if g['s'][0][2] + 60 <= x <= g['s'][-1][2] - 60]
    return q if len(q) > 1 else g['p']

# ---------- compare and rebuild ----------
# variants the app already shows (KNOWN: another data.json to take them from)
KNOWN = {(l['name'], fseq(v['stops'])) for l in (json.load(open(os.environ['KNOWN'], encoding='utf-8')) if os.environ.get('KNOWN') else D)['lines'] for dr in l['dirs'] for v in dr['variants']}
LATER = []
ZC = collections.defaultdict(collections.Counter)
for l in D['lines']:
    for dr in l['dirs']:
        for v in dr['variants']:
            for s, z in zip(v['stops'], v.get('zone') or ''): ZC[fold(s)][z] += 1
CAN = {fold(n): n for src in ('archive', 'stops') for n in D[src]}
for l in D['lines']:
    for dr in l['dirs']:
        for v in dr['variants']:
            for s in v['stops']: CAN.setdefault(fold(s), s)
changes, notes, geoch, oldheads, DBL = [], [], [], {}, []
FIX = {k.split('|')[0] for k in json.load(open('geo/fixes.json'))} if os.path.exists('geo/fixes.json') else set()
for L in D['lines']:
    L.pop('off', None)
    if off(L['name']): L['off'] = 1; notes.append(f"{L['name']}: zawieszona w tym rozkładzie"); continue
    ln = L['name']; mains = mpk_routes(ln); pats = PAT.get(ln, {})
    if not mains: notes.append(f'{ln}: brak trasy w rozkładzie MPK'); continue
    gf = gfile(ln); G = json.load(open(gf, encoding='utf-8')) if os.path.exists(gf) else {}; G2 = {}; G0 = json.dumps(G)
    # keep direction ids of the app: pair every MPK direction with the most similar old one
    old = {dr['dir']: dr for dr in L['dirs']}; ids = list(old) + [str(i) for i in range(9) if str(i) not in old]
    sim = lambda s, d: difflib.SequenceMatcher(None, fseq([x[0] for x in s]), fseq(old[d]['variants'][0]['stops']), autojunk=False).ratio() if d in old else 0
    cand = ids[:max(len(mains), len(old))]
    perm = max(itertools.permutations(cand, len(mains)), key=lambda p: sum(sim(s, d) for s, d in zip(mains, p))) if len(mains) <= 4 else ids[:len(mains)]
    dirs = []; lch = []
    for s, d in sorted(zip(mains, perm), key=lambda x: x[1]):
        mf = fseq([x[0] for x in s]); od = old.get(d); ov = {}
        for vi, v in enumerate(od['variants'] if od else []): ov.setdefault(fseq(v['stops']), (vi, v))
        P = pats.get(mf); req = {fold(n): r for n, r in s}
        want = [(mf, P['names'] if P else [x[0] for x in s], P)]
        if P:
            others = sorted([(f, q) for f, q in pats.items() if f != mf and q['dir'] == P['dir'] and f not in {fseq([x[0] for x in m]) for m in mains}], key=lambda x: -x[1]['n'])
            ok = [(f, q) for f, q in others if (ln, f) in KNOWN or any(c >= P['svc'][x] * .1 for x, c in q['svc'].items() if P['svc'][x])]      # 10 % of the trips on some kind of day
            gone = fseq(od['variants'][0]['stops']) if od else None       # a replaced main route does not stay as a variant
            LATER += [f"{ln}: {q['names'][0]} → {q['names'][-1]}" for f, q in ok if not q['live'] and (ln, f) not in KNOWN]
            want += [(f, q['names'], q) for f, q in ok if q['live'] or ((ln, f) in KNOWN and f != gone)][:3]        # not in force yet -> wait
        else:
            notes.append(f'{ln}: trasy {s[0][0]} → {s[-1][0]} nie ma w GTFS')
            if mf in ov: want += [(f, v['stops'], None) for f, (vi, v) in ov.items() if f != mf]      # main route unchanged: keep its variants
        var = []
        for f, names, q in want:
            key = f'{d}/{len(var)}'
            if f in ov:
                vi, v = ov[f]; g = G.get(f'{d}/{vi}'); v = dict(v)
                if q: v['trips'] = q['n']
                if q and q['shape'] and ln not in FIX and [fold(n) for n in v['stops']] != [fold(n) for n in q['names']]:     # double stops as in the timetable
                    rz = {fold(a): (r, z) for a, r, z in zip(v['stops'], v.get('req') or [0] * 99, v.get('zone') or '1' * 99)}
                    v['stops'] = [CAN.get(fold(n), n) for n in q['names']]; v['req'] = [rz[fold(n)][0] for n in q['names']]; v['zone'] = ''.join(rz[fold(n)][1] for n in q['names'])
                    g = make_geo(q['shape'], q['xy']); DBL.append(f"{ln} → {v['stops'][-1]}")
                if g and q and q['shape'] and ln not in FIX and len(g['s']) == len(v['stops']):
                    ng = make_geo(q['shape'], q['xy'])
                    if far(inner(ng), g['p']) or far(inner(g), ng['p']):
                        if len(v['stops']) != len(q['xy']): v['stops'], v['req'], v['zone'] = zip(*[(a, b, c) for i, (a, b, c) in enumerate(zip(v['stops'], v['req'], v['zone'])) if i == 0 or fold(v['stops'][i - 1]) != fold(a)]); v['stops'], v['req'], v['zone'] = list(v['stops']), list(v['req']), ''.join(v['zone'])
                        g = ng; geoch.append(f"{ln} → {v['stops'][-1]}")
            else:
                nm = [CAN.get(fold(n), n) for n in names]; oz = {fold(a): z for v0 in (od['variants'] if od else []) for a, z in zip(v0['stops'], v0.get('zone') or '')}; z = []
                for n in nm: z.append(oz.get(fold(n)) or (ZC[fold(n)].most_common(1)[0][0] if ZC[fold(n)] else (z[-1] if z else '1')))
                v = {'stops': nm, 'req': [req.get(fold(n), 0) for n in nm], 'trips': q['n'] if q else (od['variants'][0]['trips'] if od else 1), 'head': nm[-1], 'zone': ''.join(z)}
                g = make_geo(q['shape'], q['xy']) if q and q['shape'] else stitch(nm)
            v['req'] = [req.get(fold(n), r) for n, r in zip(v['stops'], v.get('req') or [0] * len(v['stops']))]
            var.append(v)
            if g: G2[key] = g
        of = [fseq(v['stops']) for v in (od['variants'] if od else [])]; nf = [fseq(v['stops']) for v in var]
        if of != nf:
            lch.append(('NOWA TRASA ' if not of or of[0] != nf[0] else 'warianty ') + f"{var[0]['stops'][0]} → {var[0]['stops'][-1]}" + (f" (było: {od['variants'][0]['stops'][0]} → {od['variants'][0]['stops'][-1]})" if of and of[0] != nf[0] else ''))
        dirs.append({**(od or {}), 'dir': d, 'head': var[0]['stops'][-1], 'variants': var})
        oldheads[(ln, d)] = od['head'] if od else None
    if lch or len(dirs) != len(L['dirs']): changes.append((ln, lch))
    L['dirs'] = dirs
    for g in G2.values():
        for a, b in zip(g['s'], g['s'][1:]):
            if b[2] < a[2]: b[2] = a[2]
    if AS: GEOOUT[ln] = (json.dumps(G2) != G0, G2); continue
    if json.dumps(G2) != G0 and not DRY: json.dump(G2, open(gf, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
for ln, c in changes: print('linia', ln, '|', ' ; '.join(c))
print('podwójne postoje poprawione:', ', '.join(DBL) or '-'); print('zmienione linie:', len(changes)); print('nowy przebieg na mapie:', ', '.join(geoch) or '-')
for n in notes: print('uwaga', n)
print('czekają na wejście w życie:', ', '.join(LATER) or '-')

# archive -> back in use, and one spelling everywhere: a recording whose name differs from the
# timetable's only in spelling (e.g. "Świętej Gertrudy" vs "św. Gertrudy") is renamed to the timetable's name
used_names = {n for l in D['lines'] for dr in l['dirs'] for v in dr['variants'] for n in v['stops']}
back, renamed = [], []
for n in sorted(used_names):
    if n in D['stops']: continue
    for src in ('stops', 'archive'):
        k = next((k for k in D[src] if fold(k) == fold(n)), None)
        if k is None: continue
        e = D[src].pop(k); e.pop('n', None); D['stops'][n] = e
        if k != n: renamed.append(f'{k} → {n}')
        if src == 'archive': back.append(n)
        for l in D['lines']:
            for dr in l['dirs']:
                for v in dr['variants']: v['stops'] = [n if x == k else x for x in v['stops']]
                if dr.get('head') == k: dr['head'] = n
        break
if renamed: print('nazwy:', ', '.join(renamed)); changes.append(('', '', 0, []))
if back:
    print('z archiwum:', ', '.join(back)); changes.append(('', '', 0, []))

# stops not used by any line any more -> archive
used = {s for l in D['lines'] for dr in l['dirs'] for v in dr['variants'] for s in v['stops']}
moved = []
for n in list(D['stops']):
    if n not in used:
        e = D['stops'].pop(n); e['n'] = f'nieużywany od {folder}'; D['archive'][n] = e; moved.append(n)
if moved: print('do archiwum:', ', '.join(moved))
nores = sorted(n for n in used if n not in D['stops'])
if nores: print('brak nagrania:', ', '.join(nores))

# ---------- line announcements follow the directions ----------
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


PACK = {'k': None, 'buf': b''}
def add_audio(mp3):
    if PACK['k'] is None: PACK['k'] = f'T{AS}' if AS else D['npacks']
    off = len(PACK['buf']); PACK['buf'] += mp3
    return PACK['k'], [off, len(mp3)]
def clip(e, t): return open(f"packs/{e['k']:03d}.mp3", 'rb').read()[e[t][0]:sum(e[t])]
made, lost, noint = [], [], []
for L in D['lines']:
    if L.get('off'): continue
    ln = L['name']; terms = {}                       # wanted announcement -> destination
    said = {}                                        # destination -> recording we have now
    for dr in L['dirs']:
        k = f"{ln}|{dr['dir']}"; h = oldheads.get((ln, dr['dir'])) or dr['head']
        if k in D['intros']: said[fold(h)] = D['intros'].pop(k)
        terms[k] = dr['head']
        for v in dr['variants']:
            if fold(v['stops'][-1]) != fold(dr['head']): terms[f"{ln}@{v['stops'][-1]}"] = v['stops'][-1]
    for k in [k for k in D['intros'] if k.split('@')[0] == ln or k.split('|')[0] == ln]:
        e = D['intros'].pop(k)
        if '@' in k: said.setdefault(fold(k.split('@')[1]), e)
    for k, dest in terms.items():
        e = said.get(fold(dest))
        if e is None and ln in D.get('nums', {}):
            h = D['stops'].get(dest) or D['archive'].get(dest)
            if h:
                try: p, a = add_audio(compose_intro(clip(D['nums'][ln], 'a'), clip(h, 'p'))); e = {'k': p, 'a': a}; made.append(f'{ln} → {dest}')
                except Exception as x: print('zapowiedź liniowa', ln, x)
        if e: D['intros'][k] = e
        elif '|' in k: noint.append(ln)
print('nowe zapowiedzi liniowe:', ', '.join(made) or '-'); print('bez zapowiedzi liniowej:', ', '.join(dict.fromkeys(noint)) or '-')

if AS:
    import shutil
    out = f'trasy/{folder}'; shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    b = {l['name']: l for l in BASE['lines']}
    route = lambda l: [[r['dir'], r['head'], [[v['stops'], v['req']] for v in r['variants']]] for r in l['dirs']] if l else None
    ch = [l for l in D['lines'] if l['dirs'] and (route(l) != route(b.get(l['name'])) or GEOOUT.get(l['name'], (0,))[0])]
    OFF = sorted(l['name'] for l in D['lines'] if l.get('off'))
    main = lambda l: [[r[0], r[1], r[2][0]] for r in route(l)] if l else None      # only the main routes, without variants
    names = {l['name'] for l in ch}; ofline = lambda k: re.split(r'[|@]', k)[0]
    used = {s for l in ch for r in l['dirs'] for v in r['variants'] for s in v['stops']}
    json.dump({'sched': folder, 'from': SCH['from'][:10], 'lines': ch, 'gone': GONE, 'off': OFF,
               'changed': sorted((l['name'] for l in ch if main(l) != main(b.get(l['name']))), key=lambda x: (int(re.match(r'\d+', x).group()) if re.match(r'\d+', x) else 10**6, x)),
               'variants': sorted(l['name'] for l in ch if main(l) == main(b.get(l['name'])) and route(l) != route(b.get(l['name']))),
               'new': sorted(names - set(b)), 'intros': {k: e for k, e in D['intros'].items() if ofline(k) in names},
               'stops': {n: D['stops'][n] for n in used if n in D['stops'] and n not in BASE['stops'] and n not in BASE['archive']}},
              open(f'{out}/data.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    for n in names: json.dump(GEOOUT[n][1], open(f"{out}/{os.path.basename(gfile(n))}", 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    if PACK['buf']: open(f'{out}/pack.mp3', 'wb').write(PACK['buf'])
    print('trasy od', folder, '| zmiany (z wariantami i mapą):', sorted(names), '| nie kursują:', OFF, '| znikają:', GONE); sys.exit(0)

D['sched'] = folder                                   # the timetable the routes come from
D['updated'] = __import__('datetime').date.today().isoformat()   # when it was last checked
if not DRY:
    if PACK['buf']:
        open(f"packs/{PACK['k']:03d}.mp3", 'wb').write(PACK['buf']); D['npacks'] = PACK['k'] + 1
    json.dump(D, open('data.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
