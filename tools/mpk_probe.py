import urllib.request,sys
for u in ['https://services.mpk.amistad.pl/mpk/schedules/public']:
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0','Accept':'application/cbor, */*'}),timeout=30)
        b=r.read();print(u,r.status,r.headers.get('content-type'),len(b),b[:200].hex())
    except Exception as e: print(u,'ERR',e)
