import json, urllib.request, os, sys, csv, io, collections
UA={'User-Agent':'parteicheck-probe'}
out=sys.argv[1]; os.makedirs(out,exist_ok=True)
def get(u): return urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=300).read()
def dec(b):
    try: return b.decode('utf-8-sig')
    except UnicodeDecodeError: return b.decode('latin-1')
log=open(f'{out}/qp_log.txt','w')
def L(*a): print(*a,file=log,flush=True)
for slug in ['liste-des-questions-parlementaires','liste-des-presences-en-seances-publiques','liste-des-votes-en-seances-plenieres']:
    d=json.loads(get(f'https://data.public.lu/api/1/datasets/{slug}/'))
    r=sorted([x for x in d['resources'] if x['format']=='csv'],key=lambda x:x['last_modified'])[-1]
    rows=list(csv.reader(io.StringIO(dec(get(r['url'])))))
    L('==',slug,len(rows),r['last_modified']); L(rows[0])
    for x in rows[1:4]+rows[-3:]: L([c[:150] for c in x])
    h=rows[0]
    for i,c in enumerate(h):
        vals=collections.Counter(x[i] for x in rows[1:] if len(x)>i)
        if len(vals)<40: L('  col',i,c,vals.most_common(15))
        else: L('  col',i,c,'distinct',len(vals), 'min',min(vals),'max',max(vals)[:40])
d=json.loads(get('https://data.public.lu/api/1/datasets/detail-des-questions-et-reponses-parlementaires-incluant-le-texte-complet/'))
for r in d['resources']:
    if r['format']=='txt' and '2023-2028' in r['url']:
        t=dec(get(r['url'])); L('== QP TXT',len(t)); L(t[:4000])
