# reduce plan-attributes + service-area zips to small CSVs of on-exchange individual silver medical plans
import zipfile,csv,io,sys
y=sys.argv[1]; H=sys.argv[2]
def rows(p):
    z=zipfile.ZipFile(p); n=[i for i in z.namelist() if i.lower().endswith('.csv')][0]
    return csv.DictReader(io.TextIOWrapper(z.open(n),'latin1'))
k=lambda s:''.join(c for c in s.lower() if c.isalnum())
seen={}
for r in rows(f'{H}/dl/ffm/pa{y}.zip'):
    r={k(a):b for a,b in r.items() if a}
    if r.get('marketcoverage')!='Individual' or r.get('dentalonlyplan')!='No' or r.get('metallevel')!='Silver': continue
    if 'Off' in r.get('qhpnonqhptypeid','') : continue
    pid=r['planid']
    if not pid.endswith('-01'): continue
    seen[r['standardcomponentid']]=[r['statecode'],r['standardcomponentid'],r['serviceareaid'],r.get('ehbpercenttotalpremium',''),r.get('mehbinntier1individualmoop',''),r.get('mehbinntier1familymoop','') or r.get('mehbinntier1familypergroupmoop',''),r.get('tehbinntier1individualmoop',''),r.get('tehbinntier1familymoop','') or r.get('tehbinntier1familypergroupmoop','')]
csv.writer(open(f'{H}/ffm/plans{y}.csv','w')).writerows(seen.values())
s=set()
for r in rows(f'{H}/dl/ffm/sa{y}.zip'):
    r={k(a):b for a,b in r.items() if a}
    if r.get('marketcoverage')!='Individual' or r.get('dentalonlyplan')=='Yes': continue
    s.add((r['statecode'],r['issuerid'],r['serviceareaid'],r['coverentirestate'],r['county'],r['partialcounty']))
csv.writer(open(f'{H}/ffm/sa{y}.csv','w')).writerows(sorted(s))
print(y,len(seen),len(s),next(iter(seen.values())))
