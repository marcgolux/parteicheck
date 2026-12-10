import json, urllib.request, os, sys, subprocess
UA={'User-Agent':'Mozilla/5.0 parteicheck-probe'}
out=sys.argv[1]; os.makedirs(out,exist_ok=True)
docs={'2023':'https://gouvernement.lu/dam-assets/documents/dossier/formation-gouvernement-2023/accord-coalition.pdf',
'2018':'https://gouvernement.lu/dam-assets/documents/actualites/2018/12-decembre/Accord-de-coalition-2018-2023.pdf',
'2013':'https://gouvernement.lu/dam-assets/fr/dossiers/gouv-2013/assermentation/programme-gouvernemental.pdf',
'2004':'https://santesecu.public.lu/dam-assets/fr/publications/d/declaration-gouvernementale-2004-fr-lb/declaration-gouvernementale-2004-fr.pdf'}
for y,u in docs.items():
    try:
        r=urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=300).read()
        open('/tmp/k.pdf','wb').write(r)
        subprocess.run(['pdftotext','/tmp/k.pdf','/tmp/k.txt'],check=True)
        pages=open('/tmp/k.txt',encoding='utf-8',errors='replace').read().split('\f')
        json.dump({'url':u,'pages':pages},open(f'{out}/{y}_pages.json','w'),ensure_ascii=False)
        print(y,len(pages))
    except Exception as e: print('ERR',y,e)
