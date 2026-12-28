# Pobiera rozkłady ze strony MPK (services.mpk.amistad.pl) do rozklady/db/<data>/.
# Uruchamiane codziennie przez GitHub Actions; nowy rozkład trafia do nowego folderu z datą,
# a poprzednie zostają jako archiwum.
import urllib.request, urllib.error, json, os, sys, time, cbor2, concurrent.futures as cf
B = 'https://services.mpk.amistad.pl/mpk/'
OUT = 'rozklady/db'
import threading
_lock = threading.Lock(); _next = [0.0]
RATE = float(os.environ.get('MPK_RATE', '5'))          # requests per second, all threads together
def _slot():
    with _lock:
        now = time.time(); t = max(now, _next[0]); _next[0] = t + 1.0 / RATE
    if t > now: time.sleep(t - now)
class Blocked(Exception): pass
_blocked = threading.Event()                          # the server refused (403): ask for nothing more in this run
def get(p, tries=12):
    for t in range(tries):
        if _blocked.is_set(): raise Blocked()
        _slot()
        try:
            r = urllib.request.urlopen(urllib.request.Request(B + p, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/cbor'}), timeout=60)
            return cbor2.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 403: _blocked.set(); print('serwer MPK odmówił (403) – koniec pobierania w tym uruchomieniu', flush=True); raise Blocked()
            if t == tries - 1 or e.code in (400, 403, 404): raise
            if e.code == 429:                      # too many requests: wait and slow everybody down
                wait = float(e.headers.get('Retry-After') or 20 + 10 * t)
                with _lock: _next[0] = max(_next[0], time.time() + wait)
            else: time.sleep(2 + 3 * t)
        except Exception:
            if t == tries - 1: raise
            time.sleep(2 + 3 * t)
def commit(msg):
    if not os.environ.get('GITHUB_ACTIONS'): return
    os.system(f'git add rozklady/db && git commit -q -m "{msg}" && git pull -q --rebase && git push -q')
def J(o): return json.loads(json.dumps(o, ensure_ascii=False, default=str))
def compact_tt(st):
    return {'d': [[t.get('dayName'), bool(t.get('isInEffect')), [[r['hour'], r['minutes']] for r in t.get('rows', [])], J(t.get('legend', []))] for t in st.get('timetables', [])],
            'desc': st.get('description') or '', 'vf': st.get('validFrom'), 'cd': J(st.get('carrierDescription'))}
def fetch_line(sid, line, ex):
    h = line['header']; out = {'h': J(h), 'carrier': J(line.get('carrier')), 'variants': [J(v) for v in line['variants']], 'vg': {}, 'tt': {}}
    jobs = []
    for v in line['variants']:
        if v.get('parentId') is not None: continue
        vid = v['header']['id']
        vg = get(f'schedule/variantGroup/{vid}?scheduleId={sid}')
        els = []
        for e in vg['elements']:
            typ, d = e['element'][0], e['element'][1] or {}
            els.append([typ, d.get('id'), d.get('name'), bool(d.get('onDemand')), J(e.get('variants') or {})])
        out['vg'][vid] = {'children': [J(c['header']) for c in vg.get('children', [])], 'el': els}
        stops = [x for x in els if x[0] == 'Stop' and vid in x[4] and x[4][vid] is not None]
        for x in stops[:-1]:                      # every stop of the main variant except the terminus
            jobs.append((f'{vid}|{x[1]}', ex.submit(get, f'schedule/variant/{vid}/{x[1]}?scheduleId={sid}')))
    for k, f in jobs:
        try: out['tt'][k] = compact_tt(f.result())
        except Blocked: raise                          # an incomplete line is not saved; the next run gets it whole
        except Exception as e: print('ERR', k, e, flush=True)
    return h['id'], out
def main():
    pub = get('schedules/public')
    os.makedirs(OUT, exist_ok=True)
    ip = f'{OUT}/index.json'
    idx = json.load(open(ip)) if os.path.exists(ip) else {'schedules': []}
    have = {s['sid'] for s in idx['schedules'] if not s.get('partial')}
    for s in sorted(pub['all'], key=lambda s: s['schedule']['scheduleInCalendar']['scheduleId'] != pub['current']):
        sid = s['schedule']['scheduleInCalendar']['scheduleId']
        if sid in have and '--force' not in sys.argv: continue
        name = s['displayName']                      # e.g. 2026.11.29
        y, m, d = name.split('.'); folder = f'{int(d)}.{int(m)}.{y}'
        L = get(f'schedule/lines?scheduleId={sid}')
        lines, groups = [], []
        for g in ('tramLines', 'busLines'):
            for gr in L.get(g, []):
                groups.append({'kind': g, 'name': gr.get('namePl', ''), 'lines': [l['header']['id'] for l in gr['lines']]})
                lines += gr['lines']
        dst = f'{OUT}/{folder}/l'; os.makedirs(dst, exist_ok=True)
        json.dump({'sid': sid, 'name': name, 'groups': groups, 'partial': True}, open(f'{OUT}/{folder}/lines.json', 'w'), ensure_ascii=False, separators=(',', ':'))
        todo = [l for l in lines if not os.path.exists(f"{dst}/{l['header']['id']}.json")]   # resume an interrupted download
        n = len(lines) - len(todo); t0 = time.time()
        with cf.ThreadPoolExecutor(8) as ex, cf.ThreadPoolExecutor(3) as lx:
            def safe_line(l):
                try: return fetch_line(sid, l, ex)
                except Blocked: return None, None
                except Exception as e: print('ERR line', l['header']['id'], e, flush=True); return None, None
            for lid, data in lx.map(safe_line, todo):
                if lid is None: continue
                json.dump(data, open(f'{dst}/{lid}.json', 'w'), ensure_ascii=False, separators=(',', ':')); n += 1
                if n % 10 == 0: print(folder, n, '/', len(lines), int(time.time() - t0), 's', flush=True)
                if n % 30 == 0: commit(f'Rozkłady MPK {folder}: {n}/{len(lines)} linii')
        missing = [l['header']['id'] for l in lines if not os.path.exists(f"{dst}/{l['header']['id']}.json")]
        if missing: print('missing', missing, flush=True); commit(f'Rozkłady MPK {folder}: {n}/{len(lines)} linii'); break   # finish in the next run
        json.dump({'sid': sid, 'name': name, 'groups': groups}, open(f'{OUT}/{folder}/lines.json', 'w'), ensure_ascii=False, separators=(',', ':'))
        idx['schedules'] = [x for x in idx['schedules'] if x['sid'] != sid] + [{'sid': sid, 'folder': folder, 'name': name,
            'from': s['schedule']['scheduleInCalendar']['scope']['from'], 'published': s['schedule'].get('publishedAt'), 'lines': n}]
        json.dump(idx, open(ip, 'w'), ensure_ascii=False, indent=1)
        print('fetched', folder, n, 'lines')
        if '--all' not in sys.argv: break         # one schedule per run (current first); the next one comes with the next daily run
    idx['current'] = next((x['folder'] for x in idx['schedules'] if x['sid'] == pub['current']), idx.get('current'))
    idx['schedules'].sort(key=lambda x: x['from'] or '')
    json.dump(idx, open(ip, 'w'), ensure_ascii=False, indent=1)
main()
