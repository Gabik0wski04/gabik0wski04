#!/usr/bin/env python3
"""Kody słupków (np. 461-01) dla przystanków bez kodu.
Kody bierze tylko z pliku stops.txt w GTFS ZTP (rozkłady dalej są ze strony MPK).
Wynik: rozklady/db/kody.json  {stopId: kod}. Ręczne wpisy: rozklady/kody-reczne.json."""
import csv, glob, io, json, re, sys, unicodedata, urllib.request, zipfile

def norm(s):
    s = unicodedata.normalize('NFC', s).lower().replace('"', '')
    return re.sub(r'[\s.]+', '', s)

gt = {}
for k in 'ATM':
    try:
        data = urllib.request.urlopen(f'https://gtfs.ztp.krakow.pl/GTFS_KRK_{k}.zip', timeout=120).read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for r in csv.DictReader(io.TextIOWrapper(z.open('stops.txt'), 'utf-8-sig')):
                if r.get('stop_code'):
                    gt.setdefault((norm(r['stop_name']), r.get('stop_desc', '').strip().strip('"')), r['stop_code'])
    except Exception as e:
        print('GTFS', k, e, file=sys.stderr)
if not gt:
    sys.exit('brak GTFS – kody bez zmian')

out = {}
for f in glob.glob('rozklady/db/*/l/*.json'):
    L = json.load(open(f, encoding='utf-8'))
    for g in L.get('vg', {}).values():
        for e in g['el']:
            if e[0] != 'Stop':
                continue
            m = re.match(r'(.*?)\s+(\d\d)(?:\s+NŻ)?$', e[2].strip())
            name, plat = (m.group(1), m.group(2)) if m else (e[2].strip(), '01')
            c = gt.get((norm(name), plat))
            if c:
                out[str(e[1])] = c
json.dump(out, open('rozklady/db/kody.json', 'w', encoding='utf-8'), ensure_ascii=False, sort_keys=True)
print('kody:', len(out))
