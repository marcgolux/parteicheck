import json, urllib.request, urllib.parse, csv, io, os, sys
UA={'User-Agent':'parteicheck-probe'}
out=sys.argv[1]; os.makedirs(out,exist_ok=True)
log=open(f'{out}/log.txt','w')
def L(*a): print(*a); print(*a,file=log,flush=True)
def get(u,n=None):
    r=urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=120); return r.read(n) if n else r.read()
try:
    org=json.loads(get('https://data.public.lu/api/1/datasets/la-liste-des-votes/'))['organization']
    L('ORG',org.get('id'),org.get('slug'))
    d=json.loads(get(f"https://data.public.lu/api/1/organizations/{org['id']}/datasets/?page_size=100"))
    for x in d['data']:
        L('DS',x['slug'],'|',x['title'],'|',x.get('last_modified'))
        for r in x['resources'][:6]: L('   R',r['format'],r.get('filesize'),r['last_modified'],r['url'])
except Exception as e: L('ERR org',e)
for slug in ['la-liste-des-interventions','liste-des-interventions','interventions']:
    pass
# sample every csv dataset with 'interv' or 'compte' or 'seance' in slug
try:
    for x in d['data']:
        s=x['slug']
        if any(k in s for k in ['interv','compte','seance','debat','proces','transcri','verbatim']):
            rs=sorted([r for r in x['resources'] if r['format'] in ('csv','json','xml','xlsx')],key=lambda r:r['last_modified'])
            for r in rs[-2:]:
                raw=get(r['url'],400000)
                open(f"{out}/{s}.{r['format']}.head",'wb').write(raw[:400000])
                L('SAMPLE',s,r['format'],len(raw))
except Exception as e: L('ERR sample',e)
for u in ['https://www.chd.lu/fr/comptes-rendus','https://www.chd.lu/de/comptes-rendus','https://www.chd.lu/fr/seances-publiques','https://www.chd.lu/robots.txt','https://www.chd.lu/sitemap.xml']:
    try:
        raw=get(u,600000); open(f"{out}/"+urllib.parse.quote(u,'')[:120]+'.html','wb').write(raw); L('PAGE',u,len(raw))
    except Exception as e: L('ERR',u,e)
