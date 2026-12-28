#!/usr/bin/env python3
"""Zadania (brygady) dla symulatora sterownika: zp/{pow,sob,nd}/<linia>-<nr>.json + index.json i zp/stops_xy.json.
Z aktualnego GTFS ZTP; "na żądanie" i pisownia nazw z data.json. Uruchamiane po sync_routes.py.
Użycie lokalne: python3 tools/build_zp.py [katalog z rozpakowanym GTFS]"""
import collections, csv, datetime as dt, io, json, os, re, shutil, sys, unicodedata, urllib.request, zipfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(ROOT)
LOCAL = next((a for a in sys.argv[1:] if os.path.isdir(a)), None)
src = open('tools/sync_routes.py', encoding='utf-8').read()
exec(src[src.index('def clean(n)'):src.index('def fseq')]); exec(src[src.index('def gtfs_feeds():'):src.index('# ---------- current MPK timetable')])
D = json.load(open('data.json', encoding='utf-8')); LINES = {l['name'] for l in D['lines']}
CAN = {}; REQ = {}
for l in D['lines']:
    for dr in l['dirs']:
        for v in dr['variants']:
            for s, r in zip(v['stops'], v['req']): CAN.setdefault(fold(s), s); REQ[(l['name'], fold(s))] = r
def easter(y):
    a, b, c = y % 19, y // 100, y % 100; d, e = b // 4, b % 4; g = (8 * b + 13) // 25; h = (19 * a + b - d - g + 15) % 30
    m = (a + 11 * h) // 319; r = (2 * e + 2 * (c // 4) - c % 4 - h + m + 32) % 7; n = (h - m + r + 90) // 25; return dt.date(y, n, (h - m + r + n + 19) % 32)
def holiday(d):
    e = easter(d.year); return (d.month, d.day) in {(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 24), (12, 25), (12, 26)} or d in {e, e + dt.timedelta(1), e + dt.timedelta(60)}
def daykind(d): return 'nd' if holiday(d) or d.weekday() == 6 else 'sob' if d.weekday() == 5 else 'pow'
today = dt.date.today(); DUTY = {k: {} for k in ('pow', 'sob', 'nd')}; XY = {}
def nk(z): return [int(x) if x.isdigit() else x for x in re.split(r'(\d+)', z)]
nf = 0
for fk, op in gtfs_feeds():
    nf += 1; routes = {r['route_id']: r['route_short_name'] for r in csv.DictReader(op('routes.txt'))}
    stops = {}
    for r in csv.DictReader(op('stops.txt')):
        n = clean(r['stop_name']); n = CAN.get(fold(n), n); stops[r['stop_id']] = n; XY.setdefault(n, [round(float(r['stop_lat']), 5), round(float(r['stop_lon']), 5)])
    svc = collections.defaultdict(set)
    for r in csv.DictReader(op('calendar_dates.txt')):
        if r['exception_type'] == '1': svc[r['date']].add(r['service_id'])
    wk = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    cal = list(csv.DictReader(op('calendar.txt')))
    for i in range(45):
        d = today + dt.timedelta(i); q = d.strftime('%Y%m%d')
        for r in cal:
            if r[wk[d.weekday()]] == '1' and r['start_date'] <= q <= r['end_date']: svc[q].add(r['service_id'])
    trips = [r for r in csv.DictReader(op('trips.txt')) if routes.get(r['route_id']) in LINES]
    cnt = collections.Counter(r['service_id'] for r in trips); pick = {}
    for i in range(45):
        d = today + dt.timedelta(i); k = daykind(d); s = svc.get(d.strftime('%Y%m%d'), set())
        if k not in pick and sum(cnt[x] for x in s): pick[k] = s
    st = collections.defaultdict(list); need = {r['trip_id'] for r in trips if any(r['service_id'] in s for s in pick.values())}
    for r in csv.DictReader(op('stop_times.txt')):
        if r['trip_id'] in need: h, m, _ = r['departure_time'].split(':'); st[r['trip_id']].append((int(r['stop_sequence']), int(h) * 60 + int(m), r['stop_id']))
    for k, s in pick.items():
        blocks = collections.defaultdict(list)
        for r in trips:
            if r['service_id'] not in s or not st.get(r['trip_id']): continue
            ln = routes[r['route_id']]; q = []; pid = None; sq = sorted(st[r['trip_id']])
            for j, (_, t, sid) in enumerate(sq):
                n = stops[sid]
                # two platforms of one stop in a row = two stops, except on a tram's own loop at the start / end
                if q and q[-1][1] == n and (sid == pid or (fk == 'T' and j in (1, len(sq) - 1))): continue
                pid = sid
                q.append([t, n, REQ.get((ln, fold(n)), 0)])
            if len(q) > 1: blocks[r['block_id'] or r['trip_id']].append({'l': ln, 's': q})
        for b in blocks.values(): b.sort(key=lambda t: t['s'][0][0])
        if fk == 'T':                    # the tram feed has no duty numbers: count them per line, by first departure
            c = collections.Counter()
            for b in sorted(blocks.values(), key=lambda b: b[0]['s'][0][0]):
                ln = b[0]['l']; c[ln] += 1; DUTY[k][f'{ln}-{c[ln]:02d}'] = b
        else:
            for z, b in blocks.items(): DUTY[k][z.replace('/', '_')] = b
if nf < 3 or not all(DUTY.values()): sys.exit('GTFS niepełny – zadania bez zmian')
for k, q in DUTY.items():
    shutil.rmtree(f'zp/{k}', ignore_errors=True); os.makedirs(f'zp/{k}')
    ks = sorted(q, key=nk); json.dump(ks, open(f'zp/{k}/index.json', 'w', encoding='utf-8'), ensure_ascii=False)
    for z in ks: json.dump({'zp': z, 't': q[z]}, open(f'zp/{k}/{z}.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
old = json.load(open('zp/stops_xy.json', encoding='utf-8')); old.update(XY); json.dump(old, open('zp/stops_xy.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print({k: len(v) for k, v in DUTY.items()})
