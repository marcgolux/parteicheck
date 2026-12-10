import json, urllib.request, os, sys, re, subprocess
UA={'User-Agent':'parteicheck-probe'}
out=sys.argv[1]; os.makedirs(out,exist_ok=True)
def get(u): return urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=300).read()
d=json.loads(get('https://data.public.lu/api/1/datasets/chamberblietchen-globalise-par-session-legislative/'))
res={r['title']:r['url'] for r in d['resources']}
for name in ['2010-2011.pdf','2019-2020.pdf','2005-2006.pdf']:
    open('/tmp/x.pdf','wb').write(get(res[name]))
    subprocess.run(['pdftotext','/tmp/x.pdf','/tmp/x.txt'])
    t=open('/tmp/x.txt',encoding='utf-8',errors='replace').read()
    pages=t.split('\f')
    mid=len(pages)//2
    open(f'{out}/raw_{name}.txt','w').write('\n=====PAGE=====\n'.join(pages[mid:mid+4]))
    open(f'{out}/raw_{name}_p20.txt','w').write('\n=====PAGE=====\n'.join(pages[20:23]))
    print(name,len(pages))
# new format non-layout sample
open('/tmp/x.pdf','wb').write(get(res['2023-2028.pdf']))
subprocess.run(['pdftotext','-f','400','-l','403','/tmp/x.pdf',f'{out}/raw_2023_p400.txt'])
