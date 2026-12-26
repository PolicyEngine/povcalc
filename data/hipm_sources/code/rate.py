# CMS HC.gov rate PUF -> silver on-exchange plan x rating area rates at ages 27 and 40 (range-resumed download, in memory)
import sys,urllib.request,zipfile,io,csv,time
y,H=sys.argv[1:3]; U=f'https://download.cms.gov/marketplace-puf/{y}/rate-puf.zip'; t0=time.time()
n=int(urllib.request.urlopen(urllib.request.Request(U,method='HEAD'),timeout=30).headers['Content-Length']); b=bytearray()
while len(b)<n and time.time()-t0<130:
    try:
        r=urllib.request.urlopen(urllib.request.Request(U,headers={'Range':f'bytes={len(b)}-'}),timeout=15)
        while True:
            c=r.read(1<<18)
            if not c: break
            b+=c
    except Exception as e: print('retry',len(b),type(e).__name__); time.sleep(1)
print(y,'bytes',len(b),n,round(time.time()-t0)); assert len(b)==n
keep={l.split(',')[1] for l in open(f'{H}/ffm/plans{y}.csv')}
z=zipfile.ZipFile(io.BytesIO(bytes(b))); out={}
for nm in z.namelist():
    if not nm.lower().endswith('.csv'): continue
    f=io.TextIOWrapper(z.open(nm),'latin1'); h=[x.strip().strip('"') for x in next(csv.reader([f.readline()]))]
    i=[h.index(x) for x in ('PlanId','RatingAreaId','Age','IndividualRate','RateEffectiveDate')]
    for r in csv.reader(f):
        if len(r)<=i[3] or r[i[0]] not in keep: continue
        a=r[i[2]]
        if a in('27','40') or not a[:1].isdigit(): out[(r[i[0]],r[i[1]],a,r[i[4]])]=r[i[3]]
csv.writer(open(f'{H}/ffm/rate{y}.csv','w')).writerows([*k,v] for k,v in sorted(out.items()))
print(y,'rows',len(out),'plans',len({k[0] for k in out}),'of',len(keep),'states',len({k[0][5:7] for k in out}),'dates',sorted({k[3] for k in out})[:4])
