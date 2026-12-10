import json, urllib.request, os, sys, re, subprocess
UA={'User-Agent':'Mozilla/5.0 parteicheck-probe'}
out=sys.argv[1]; os.makedirs(out,exist_ok=True)
log=open(f'{out}/log.txt','w')
def L(*a): print(*a); print(*a,file=log,flush=True)
def get(u): return urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=300).read()
docs={}
for slug,key in [('accord-de-coalition-2023-2028','2023'),('accord-de-coalition-2018-2023-1','2018')]:
    try:
        d=json.loads(get(f'https://data.public.lu/api/1/datasets/{slug}/'))
        for r in d['resources']: L(key,r['title'],r['format'],r['url'])
        pdfs=[r for r in d['resources'] if r['format']=='pdf']
        docs[key]=[r['url'] for r in pdfs]
    except Exception as e: L('ERR',slug,e)
docs['2013']=['https://gouvernement.lu/dam-assets/fr/dossiers/gouv-2013/assermentation/programme-gouvernemental.pdf']
for y,u in [('2009','https://gouvernement.lu/fr/dossiers/2009/gouv-2009.html'),('2004','https://gouvernement.lu/fr/dossiers/2004/gouv-2004.html')]:
    try:
        h=get(u).decode('utf-8','replace')
        links=sorted(set(re.findall(r'href="([^"]+\.pdf)"',h)))
        L(y,'links',links)
        docs[y]=['https://gouvernement.lu'+l if l.startswith('/') else l for l in links if re.search(r'programme|coalition|accord',l,re.I)]
    except Exception as e: L('ERR',y,e)
docs.setdefault('2004',[]).append('https://santesecu.public.lu/dam-assets/fr/publications/d/declaration-gouvernementale-2004-fr-lb/declaration-gouvernementale-2004-fr.pdf')
st=json.load(open('stamm.json'))
for y,urls in docs.items():
    for i,u in enumerate(urls):
        try:
            open('/tmp/k.pdf','wb').write(get(u))
            subprocess.run(['pdftotext','-layout','/tmp/k.pdf','/tmp/k.txt'],check=True)
            t=open('/tmp/k.txt',encoding='utf-8',errors='replace').read()
            pages=t.split('\f'); L('DOC',y,i,u,len(pages),'Seiten')
            res=[]
            for th in st['themen']:
                if not th['instrumente']: continue
                for pn,pg in enumerate(pages,1):
                    for para in re.split(r'\n\s*\n',pg):
                        pt=' '.join(para.split())
                        if len(pt)<80: continue
                        low=pt.lower()
                        hits=[ins['id'] for ins in th['instrumente'] if any(w.lower() in low for w in ins['stichworte'])]
                        if hits and any(w in low for w in th['stichworte_fr']):
                            res.append({'thema':th['id'],'instrumente':hits,'seite':pn,'text':pt[:900]})
            json.dump({'url':u,'seiten':len(pages),'treffer':res},open(f'{out}/{y}_{i}.json','w'),ensure_ascii=False,indent=1)
            L('  treffer',len(res))
        except Exception as e: L('ERR',u,e)
