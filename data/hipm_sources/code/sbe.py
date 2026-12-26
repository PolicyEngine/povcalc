# reduce one state-exchange PUF zip to small silver on-exchange individual tables
import zipfile,csv,io,sys,re
st,y,p,H=sys.argv[1:5]
z=zipfile.ZipFile(p); k=lambda s:''.join(c for c in s.lower() if c.isalnum())
def rows(pat,ex='zzz'):
    for n in z.namelist():
        b=n.split('/')[-1].lower()
        if n.lower().endswith('.csv') and re.search(pat,b) and not re.search(ex,b) and '__macosx' not in n.lower():
            for r in csv.DictReader(io.TextIOWrapper(z.open(n),'latin1')): yield {k(a):(b or '').strip() for a,b in r.items() if a and not isinstance(b,list)}
plans={}; types={}
for r in rows('plan'):
    if r.get('marketcoverage','')[:3].lower()!='ind' or r.get('dentalonlyplan','').lower() in('yes','true'): continue
    if 'silver' not in r.get('metallevel','').lower(): continue
    q=r.get('qhpnonqhptypeid','') or r.get('qhpnonqhptype','')
    if q.lower().startswith('off') or 'non' in q.lower() and 'exchange' not in q.lower(): continue
    pid=r.get('planid',''); v=pid[-2:] if '-' in pid else '01'
    types[v]=types.get(v,0)+1
    if v!='01': continue
    s=r['standardcomponentid'] or pid.split('-')[0]
    plans[s]=[st,s,r.get('serviceareaid',''),r.get('ehbpercenttotalpremium',''),r.get('mehbinntier1individualmoop',''),r.get('mehbinntier1familymoop',''),r.get('tehbinntier1individualmoop',''),r.get('tehbinntier1familymoop','')]
rt=set(); ages=set()
for r in rows('rate'):
    pid=r.get('planid','').split('-')[0]
    if pid not in plans: continue
    a=r.get('age',''); ages.add(a)
    if a[:2] in('27','40') or not a[:1].isdigit() or a.startswith('0-9') : rt.add((pid,r.get('ratingareaid',''),r.get('tobacco',''),a,r.get('individualrate',''),r.get('rateeffectivedate',''),r.get('couple',''),r.get('primarysubscriberandonedependent',''),r.get('coupleandonedependent','')))
sa=set()
for r in rows('service'):
    if r.get('marketcoverage','')[:3].lower()!='ind': continue
    sa.add((st,r.get('issuerid',''),r.get('serviceareaid',''),r.get('coverentirestate',''),r.get('county','') or r.get('countyname',''),r.get('partialcounty','')))
csv.writer(open(f'{H}/sbe/plans_{st}{y}.csv','w')).writerows(plans.values())
csv.writer(open(f'{H}/sbe/rate_{st}{y}.csv','w')).writerows(sorted(rt))
csv.writer(open(f'{H}/sbe/sa_{st}{y}.csv','w')).writerows(sorted(sa))
print(st,y,'plans',len(plans),'rates',len(rt),'sa',len(sa),'nages',len(ages),next(iter(rt),None),next(iter(sa),None),types if not plans else '')
