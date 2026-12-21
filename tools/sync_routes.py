#!/usr/bin/env python3
"""Uaktualnia trasy w aplikacji zapowiedzi (data.json + geo/<linia>.json) na podstawie
aktualnego rozkładu pobranego ze strony MPK (rozklady/db/<data>/l/*.json).
Zmienia tylko kolejność przystanków w środku istniejących wariantów: dodaje nowe przystanki
(np. Żwirowa) i usuwa zlikwidowane. Przystanki, których już nie używa żadna linia, idą do archiwum.
Współrzędne nowych przystanków: GTFS stops.txt (ZTP) albo zp/stops_xy.json."""
import csv, difflib, glob, io, json, math, os, re, sys, unicodedata, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
DRY = '--dry' in sys.argv

def clean(n):
    n = re.sub(r'[\u3164\u115f\u1160\u200b\u00a0]', ' ', n)
    return re.sub(r'\s+', ' ', n).strip()
def base(n):
    n = re.sub(r'\s+NŻ$', '', clean(n))
    return re.sub(r'\s+\d{2}$', '', n).strip()
def fold(n):
    f = ''.join(c for c in unicodedata.normalize('NFD', n.lower()) if unicodedata.category(c) != 'Mn')
    f = re.sub(r'\bsw(ietej|ietego|\.)\s*', 'sw ', f)            # św. = Świętej / Świętego
    return re.sub(r'\s+', ' ', f).strip()

def nkey(s):
    return re.sub(r'[\s."]+', '', unicodedata.normalize('NFC', s).lower())

idx = json.load(open('rozklady/db/index.json', encoding='utf-8'))
folder = next(s['folder'] for s in idx['schedules'] if s['sid'] == idx['current'] or s['folder'] == idx['current']) \
    if any(s['sid'] == idx['current'] or s['folder'] == idx['current'] for s in idx['schedules']) else idx['current']
print('rozkład:', folder)

D = json.load(open('data.json', encoding='utf-8'))

# MPK sequences per line: list of (seq of (name, onDemand, stopId))
def mpk_seqs(line):
    f = f'rozklady/db/{folder}/l/{line}.json'
    if not os.path.exists(f): return None
    M = json.load(open(f, encoding='utf-8'))
    out = []
    for vid, g in M.get('vg', {}).items():
        vids = set()
        for e in g['el']: vids |= set((e[4] or {}).keys())
        for v in vids:
            seq = []
            for e in g['el']:
                if e[0] == 'Stop' and v in (e[4] or {}):
                    b = base(e[2])
                    if not seq or seq[-1][0] != b: seq.append((b, bool(e[3]), e[1], e[2]))
            if len(seq) >= 2: out.append((vid, seq))
    return out

# coordinates
XY = {k: v for k, v in json.load(open('zp/stops_xy.json', encoding='utf-8')).items()}
GT = {}
def load_gtfs():
    for k in 'ATM':
        try:
            data = urllib.request.urlopen(f'https://gtfs.ztp.krakow.pl/GTFS_KRK_{k}.zip', timeout=120).read()
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for r in csv.DictReader(io.TextIOWrapper(z.open('stops.txt'), 'utf-8-sig')):
                    GT.setdefault((nkey(r['stop_name']), r.get('stop_desc', '').strip()), (float(r['stop_lat']), float(r['stop_lon'])))
                    GT.setdefault((nkey(r['stop_name']), ''), (float(r['stop_lat']), float(r['stop_lon'])))
        except Exception as e:
            print('GTFS', k, 'niedostępny:', e)

def coord(full):
    m = re.match(r'(.*?)\s+(\d\d)(?:\s+NŻ)?$', full.strip())
    name, plat = (m.group(1), m.group(2)) if m else (base(full), '')
    return GT.get((nkey(name), plat)) or GT.get((nkey(name), '')) or (tuple(XY[name]) if name in XY else None)

def dist(a, b):
    k = math.cos(math.radians(a[0]))
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * k)

def project(poly, pt, dmin):
    """distance along polyline of the nearest point to pt, at or after dmin"""
    best, bd, acc = None, 1e18, 0.0
    for i in range(len(poly) - 1):
        a, b = poly[i], poly[i + 1]
        seg = dist(a, b)
        if seg > 0:
            k = math.cos(math.radians(a[0]))
            ax, ay = 0, 0; bx, by = (b[1] - a[1]) * 111320 * k, (b[0] - a[0]) * 111320
            px, py = (pt[1] - a[1]) * 111320 * k, (pt[0] - a[0]) * 111320
            t = max(0, min(1, (px * bx + py * by) / (seg * seg)))
            d = math.hypot(px - t * bx, py - t * by)
            along = acc + t * seg
            if along >= dmin - 1 and d < bd: bd, best = d, (along, a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        acc += seg
    return best

changes, newnames, FULL = [], set(), {}
need_geo = {}
for L in D['lines']:
    seqs = mpk_seqs(L['name'])
    if not seqs: continue
    for dr in L['dirs']:
        line_old = {fold(n) for v in dr['variants'] for n in v['stops']}
        for vi, v in enumerate(dr['variants']):
            old = v['stops']
            # collapse repeated neighbours (terminus arrive/depart platforms) on both sides
            grp = []
            for i, n in enumerate(old):
                if grp and fold(grp[-1][0]) == fold(n): grp[-1][1].append(i)
                else: grp.append((n, [i]))
            og = [g[0] for g in grp]
            def score(s):
                return difflib.SequenceMatcher(None, [fold(x) for x in og], [fold(x[0]) for x in s[1]], autojunk=False).ratio()
            bvg, best = max(seqs, key=score)
            line_new = {fold(x[0]) for g_, sq in seqs if g_ == bvg for x in sq}
            ofold = {fold(x): x for x in old}
            names = [ofold.get(fold(x[0])) or next((k for k in D['stops'] if fold(k) == fold(x[0])), x[0]) for x in best]
            sm = difflib.SequenceMatcher(None, [fold(x) for x in og], [fold(x) for x in names], autojunk=False)
            if sm.ratio() < 0.8: continue
            new, req, zone, done, src = [], [], [], [], []
            oreq, ozone = v.get('req') or [0] * len(old), v.get('zone') or '1' * len(old)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                inner = i1 > 0 and i2 < len(og)
                small = max(i2 - i1, j2 - j1) <= 3
                if tag == 'equal' or not (inner and small):
                    for gi in range(i1, i2):
                        for i in grp[gi][1]: new.append(old[i]); req.append(oreq[i]); zone.append(ozone[i]); src.append(i)
                    continue
                # only stops that left the whole line go out, only stops new to the whole line come in
                for gi in range(i1, i2):
                    if fold(og[gi]) in line_new:
                        for i in grp[gi][1]: new.append(old[i]); req.append(oreq[i]); zone.append(ozone[i]); src.append(i)
                    else: done.append(('-', og[gi]))
                prevz = ozone[grp[i1 - 1][1][-1]]
                for j in range(j1, j2):
                    if fold(names[j]) in line_old: continue
                    new.append(names[j]); req.append(1 if best[j][1] else 0); zone.append(prevz)
                    done.append(('+', names[j])); newnames.add(names[j]); src.append(None)
                    FULL[names[j]] = best[j][3]
            if done:
                changes.append((L['name'], dr['dir'], vi, done))
                v['stops'], v['req'], v['zone'] = new, req, ''.join(zone)
                need_geo.setdefault(L['name'], {})[f"{dr['dir']}/{vi}"] = (src, list(new))

for c in changes: print('linia', c[0], 'kier.', c[1], 'wariant', c[2], ' '.join(s + n for s, n in c[3]))
if not changes:
    print('bez zmian tras')

# geometry: keep the route line and the marks of surviving stops, add marks for new stops
if need_geo:
    load_gtfs()
    if len(sys.argv) > 1 and os.path.isdir(sys.argv[-1]):
        for f in glob.glob(os.path.join(sys.argv[-1], '*', 'stops.txt')):
            for r in csv.DictReader(open(f, encoding='utf-8-sig')):
                GT.setdefault((nkey(r['stop_name']), r.get('stop_desc', '').strip()), (float(r['stop_lat']), float(r['stop_lon'])))
                GT.setdefault((nkey(r['stop_name']), ''), (float(r['stop_lat']), float(r['stop_lon'])))
missing_xy = []
def at(poly, d):
    acc = 0
    for i in range(len(poly) - 1):
        seg = dist(poly[i], poly[i + 1])
        if acc + seg >= d and seg > 0:
            t = (d - acc) / seg
            return [round(poly[i][0] + t * (poly[i + 1][0] - poly[i][0]), 5), round(poly[i][1] + t * (poly[i + 1][1] - poly[i][1]), 5), round(d)]
        acc += seg
    return [poly[-1][0], poly[-1][1], round(acc)]
for line, vs in need_geo.items():
    gf = f'geo/{line}.json'
    if not os.path.exists(gf): continue
    G = json.load(open(gf, encoding='utf-8'))
    for key, (src, names) in vs.items():
        if key not in G: continue
        g = G[key]; poly = [p[:2] for p in g['p']]; marks = g['s']
        out = [list(marks[i]) if i is not None and i < len(marks) else None for i in src]
        for j, m in enumerate(out):
            if m is not None: continue
            lo = max([out[k][2] for k in range(j) if out[k]] or [0])
            hi = min([out[k][2] for k in range(j + 1, len(out)) if out[k]] or [g.get('len', 1e9)])
            xy = coord(FULL.get(names[j], names[j]))
            pr = project(poly, xy, lo) if xy else None
            if pr and pr[0] <= hi + 1: out[j] = [round(pr[1], 5), round(pr[2], 5), round(pr[0])]
            else:
                if not xy: missing_xy.append(names[j])
                out[j] = at(poly, (lo + hi) / 2)
        g['s'] = out
    if not DRY: json.dump(G, open(gf, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))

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
nores = sorted(n for n in newnames if n not in D['stops'])
if nores: print('brak nagrania:', ', '.join(nores))
if missing_xy: print('brak współrzędnych:', ', '.join(sorted(set(missing_xy))))
D['updated'] = __import__('datetime').date.today().isoformat()
if not DRY:
    json.dump(D, open('data.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
