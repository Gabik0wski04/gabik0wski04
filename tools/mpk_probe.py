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
        v=x['variants'][0]; vid=v.get('id') or v.get('variantId')
        vg=get(f'schedule/variantGroup/{vid}?scheduleId={sid}');json.dump(vg,open(f'tools/sample/vg_{n}.json','w'),ensure_ascii=False,indent=1,default=dflt)
        el=[e for e in vg.get('elements',[]) if e.get('type')=='Stop']
        if not el:
            for k,vv in vg.items():
                if isinstance(vv,list) and vv and isinstance(vv[0],dict) and 'type' in vv[0]: el=[e for e in vv if e.get('type')=='Stop'];break
        eid=el[0].get('id') or el[0].get('elementId')
        st=get(f'schedule/variant/{vid}/{eid}?scheduleId={sid}');json.dump(st,open(f'tools/sample/stop_{n}.json','w'),ensure_ascii=False,indent=1,default=dflt)
    except Exception as e: print('ERR',n,repr(e))
