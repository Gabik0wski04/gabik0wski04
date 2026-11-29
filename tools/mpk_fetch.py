# Pobiera rozkłady ze strony MPK (services.mpk.amistad.pl) do rozklady/db/<data>/.
# Uruchamiane codziennie przez GitHub Actions; nowy rozkład trafia do nowego folderu z datą,
# a poprzednie zostają jako archiwum.
import urllib.request, json, os, sys, time, cbor2, concurrent.futures as cf
B = 'https://services.mpk.amistad.pl/mpk/'
OUT = 'rozklady/db'
def get(p, tries=5):
    for t in range(tries):
        try:
            r = urllib.request.urlopen(urllib.request.Request(B + p, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/cbor'}), timeout=60)
            return cbor2.loads(r.read())
        except Exception as e:
            if t == tries - 1: raise
            time.sleep(2 + 3 * t)
def J(o): return json.loads(json.dumps(o, ensure_ascii=False, default=str))
def compact_tt(st):
    return {'d': [[t.get('dayName'), bool(t.get('isInEffect')), [[r['hour'], r['minutes']] for r in t.get('rows', [])], J(t.get('legend', []))] for t in st.get('timetables', [])],
            'desc': st.get('description') or '', 'vf': st.get('validFrom'), 'cd': J(st.get('carrierDescription'))}
def fetch_line(sid, line):
    h = line['header']; out = {'h': J(h), 'carrier': J(line.get('carrier')), 'variants': [J(v) for v in line['variants']], 'vg': {}, 'tt': {}}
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
            try: out['tt'][f'{vid}|{x[1]}'] = compact_tt(get(f'schedule/variant/{vid}/{x[1]}?scheduleId={sid}'))
            except Exception as ex: print('ERR', vid, x[1], ex)
    return h['id'], out
def main():
    pub = get('schedules/public')
    os.makedirs(OUT, exist_ok=True)
    ip = f'{OUT}/index.json'
    idx = json.load(open(ip)) if os.path.exists(ip) else {'schedules': []}
    have = {s['sid'] for s in idx['schedules']}
    for s in pub['all']:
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
        n = 0
        with cf.ThreadPoolExecutor(12) as ex:
            for lid, data in ex.map(lambda l: fetch_line(sid, l), lines):
                json.dump(data, open(f'{dst}/{lid}.json', 'w'), ensure_ascii=False, separators=(',', ':')); n += 1
        json.dump({'sid': sid, 'name': name, 'groups': groups}, open(f'{OUT}/{folder}/lines.json', 'w'), ensure_ascii=False, separators=(',', ':'))
        idx['schedules'] = [x for x in idx['schedules'] if x['sid'] != sid] + [{'sid': sid, 'folder': folder, 'name': name,
            'from': s['schedule']['scheduleInCalendar']['scope']['from'], 'published': s['schedule'].get('publishedAt'), 'lines': n}]
        print('fetched', folder, n, 'lines')
    idx['current'] = next((x['folder'] for x in idx['schedules'] if x['sid'] == pub['current']), idx.get('current'))
    idx['schedules'].sort(key=lambda x: x['from'] or '')
    json.dump(idx, open(ip, 'w'), ensure_ascii=False, indent=1)
main()
