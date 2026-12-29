# read zips from stdin; keep silver on-exchange plans at ages 27, 40 or family/blank
import sys,zipfile,io,csv,struct
H=sys.argv[1]; I=sys.stdin.buffer
while True:
    h=I.read(8)
    if len(h)<8: break
    y,n=struct.unpack('<II',h); z=zipfile.ZipFile(io.BytesIO(I.read(n))); keep={l.split(',')[1].encode() for l in open(f'{H}/ffm/plans{y}.csv')}; out={}
    for nm in z.namelist():
        if not nm.lower().endswith('.csv'): continue
        f=z.open(nm); hd=[x.strip().strip('"') for x in f.readline().decode('latin1').strip().split(',')]; i=[hd.index(x) for x in ('PlanId','RatingAreaId','Age','IndividualRate')]
        for l in f:
            r=l.split(b',')
            if len(r)<=i[3]: continue
            a=r[i[2]].strip(b'"')
            if a not in (b'27',b'40') and a[:1].isdigit(): continue
            q=r[i[0]].strip(b'"')
            if q in keep: out[(q.decode(),r[i[1]].strip(b'"').decode(),a.decode())]=r[i[3]].strip(b'"').decode()
    csv.writer(open(f'{H}/ffm/rate{y}.csv','w')).writerows([k[0],k[1],k[2],'',v] for k,v in sorted(out.items()))
    print(y,'rows',len(out),'plans',len({k[0] for k in out}),'of',len(keep),'states',len({k[0][5:7] for k in out}),flush=True)
