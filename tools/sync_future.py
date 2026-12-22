#!/usr/bin/env python3
"""trasy/<data>/ dla każdego rozkładu MPK, który dopiero wejdzie w życie + trasy/index.json (przełącznik daty na stronie).
Uruchamiane po sync_routes.py. Użycie lokalne: python3 tools/sync_future.py [katalog z rozpakowanym GTFS]"""
import json, os, shutil, subprocess, sys
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
idx = json.load(open('rozklady/db/index.json', encoding='utf-8')); S = sorted(idx['schedules'], key=lambda s: s['from'])
cur = next(s for s in S if idx['current'] in (s['sid'], s['folder'])); out = []; os.makedirs('trasy', exist_ok=True)
for s in S:
    if s['from'] <= cur['from']: continue
    r = subprocess.run([sys.executable, 'tools/sync_routes.py'] + sys.argv[1:], env={**os.environ, 'AS': s['folder']}); f = f"trasy/{s['folder']}/data.json"
    if r.returncode or not os.path.exists(f): print('BŁĄD', s['folder']); continue
    d = json.load(open(f, encoding='utf-8')); out.append({'folder': s['folder'], 'changed': d['changed'], 'variants': d['variants'], 'new': d['new'], 'gone': d['gone'], 'off': d['off']})
for d in os.listdir('trasy'):
    if os.path.isdir(f'trasy/{d}') and d not in {o['folder'] for o in out}: shutil.rmtree(f'trasy/{d}')
json.dump({'current': cur['folder'], 'future': out}, open('trasy/index.json', 'w', encoding='utf-8'), ensure_ascii=False)
