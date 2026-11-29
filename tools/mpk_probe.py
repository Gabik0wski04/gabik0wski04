import urllib.request,json,os,cbor2
B='https://services.mpk.amistad.pl/mpk/'
def get(p):
    r=urllib.request.urlopen(urllib.request.Request(B+p,headers={'User-Agent':'Mozilla/5.0','Accept':'application/cbor'}),timeout=60)
    return cbor2.loads(r.read())
def dflt(o):
    return str(o)
os.makedirs('tools/sample',exist_ok=True)
pub=get('schedules/public');json.dump(pub,open('tools/sample/public.json','w'),ensure_ascii=False,indent=1,default=dflt)
sid=pub['current']
L=get(f'schedule/lines?scheduleId={sid}');json.dump(L,open('tools/sample/lines.json','w'),ensure_ascii=False,indent=1,default=dflt)
# find line 1 (tram) and 240 (bus)
def find(n):
    for grp in ('tramLines','busLines'):
        for g in L.get(grp,[]):
            for x in (g.get('lines') if isinstance(g,dict) and 'lines' in g else [g]):
                h=x.get('header',x)
                if str(h.get('id'))==n: return x
for n in ['1','240']:
    x=find(n);json.dump(x,open(f'tools/sample/line_{n}.json','w'),ensure_ascii=False,indent=1,default=dflt)
    try:
        v=x['variants'][0]; vid=v['header']['id']
        vg=get(f'schedule/variantGroup/{vid}?scheduleId={sid}');json.dump(vg,open(f'tools/sample/vg_{n}.json','w'),ensure_ascii=False,indent=1,default=dflt)
        el=[e['element'][1] for e in vg['elements'] if e['element'][0]=='Stop']
        eid=el[0]['id']
        for k,e in enumerate(vg['elements'][:40]):
            if e['element'][0]!='Stop': print('ELEM',n,k,json.dumps(e,ensure_ascii=False,default=dflt)[:300])
        st=get(f'schedule/variant/{vid}/{eid}?scheduleId={sid}');json.dump(st,open(f'tools/sample/stop_{n}.json','w'),ensure_ascii=False,indent=1,default=dflt)
    except Exception as e: print('ERR',n,repr(e))

# czynaczas probe
for u in ['https://czynaczas.pl/','https://czynaczas.pl/api/krakow/stops']:
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=30);b=r.read();print('CZ',u,r.status,len(b),b[:300])
    except Exception as e: print('CZ',u,'ERR',e)
