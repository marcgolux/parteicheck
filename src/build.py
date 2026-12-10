"""Baut die Seite: python3 src/build.py <ausgabeordner>. Liest src/, schreibt index.html, logo.png, robots.txt, kopiert src/site/*."""
import json, sys, pathlib, shutil
SRC = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
d = json.loads((SRC / 'data/stammdaten.json').read_text())
d['quellen'] = json.loads((SRC / 'data/quellen.json').read_text())
d['positionen'] = json.loads((SRC / 'data/positionen.json').read_text())
qids = {q['id'] for q in d['quellen']}
for p in d['positionen']:
    t = next(t for t in d['themen'] if t['id'] == p['thema'])
    assert p['quelle'] in qids, p['id']
    assert set(p['instrumente']) <= {i['id'] for i in t['instrumente']}, p['id']
s = json.dumps(d, ensure_ascii=False).replace('</', '<\\/')
(OUT / 'index.html').write_text((SRC / 'template.html').read_text().replace('/*DATA*/null', s))
shutil.copy(SRC / 'logo.png', OUT / 'logo.png')
(OUT / 'robots.txt').write_text('User-agent: *\nAllow: /\n')
site = SRC / 'site'
if site.exists():
    shutil.copytree(site, OUT, dirs_exist_ok=True)
print(len(d['positionen']), 'Positionen ->', OUT)
