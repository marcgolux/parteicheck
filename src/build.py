"""Baut die Seite: python3 src/build.py <ausgabeordner>.

Sprachen: Lëtzebuergesch (Standard), Deutsch, Französisch. Ausgabe:
  /<lang>/index.html          aus src/template.html
  /<lang>/<seite>.html        aus src/site/<seite>.html, wenn die Seite {{t:...}}-Platzhalter enthält
  /<seite>.html               sonst unverändert (alte, noch nicht übersetzte Seiten)
  /data/..., /logo.png, /robots.txt, /index.html (Weiterleitung auf die gewählte bzw. Standardsprache)
  /<lang>/<seite>.js          ausgelagerte Seiten-Skripte (keine Inline-Skripte, siehe CSP unten und src/site/.htaccess)

Platzhalter in Seiten: {{t:schluessel}}, {{lang}}, {{langswitch}}, {{link:seite.html}}, {{ifpage:seite.html}}…{{/ifpage}} (nur wenn die Seite existiert); im Script /*I18N*/null.
Übersetzungen: src/i18n/common.<lang>.json und src/i18n/<seite>.<lang>.json (Seitendatei gewinnt), Fallback Deutsch.
"""
import json, sys, pathlib, shutil, re, html, hashlib
import checki_korpus

SRC = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
LANGS = ['lb', 'de', 'fr']
DEFAULT = 'lb'
LABEL = {'lb': 'LB', 'de': 'DE', 'fr': 'FR'}
NAME = {'lb': 'Lëtzebuergesch', 'de': 'Deutsch', 'fr': 'Français'}
I18N = SRC / 'i18n'


def load(name, lang):
    f = I18N / f'{name}.{lang}.json'
    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}


def strings(page, lang):
    d = {}
    for l in ('de', lang):          # Deutsch als Rückfall, dann Zielsprache
        d.update(load('common', l)); d.update(load(page, l))
    return d


def i18n_pages():
    site = SRC / 'site'
    return {p.name for p in site.glob('*.html') if '{{t:' in p.read_text(encoding='utf-8')} if site.exists() else set()


# Seiten, die aus einer anderen Seite entstehen (gleiches Skript, eigene Texte src/i18n/<seite>.<lang>.json):
# Platzhalter /*RUBRIK*/"…" wird durch den Seitennamen ersetzt.
ALIAS = {'wirtschaft.html': 'gewerkschaften.html'}
PAGES = i18n_pages() | {'index.html'} | {a for a, q in ALIAS.items() if (SRC / 'site' / q).exists()}


def langswitch(page, lang):
    links = ''.join(
        f'<a href="../{l}/{page}" hreflang="{l}" lang="{l}" title="{NAME[l]}"{" aria-current=\"true\"" if l == lang else ""}>{LABEL[l]}</a>'
        for l in LANGS)
    return ('<nav class="langsw" aria-label="Sprooch / Sprache / Langue" style="display:flex;gap:6px;margin-top:10px">' + links + '</nav>'
            '<style>.langsw a{font:600 13px/1 system-ui,sans-serif;padding:5px 8px;border:1px solid currentColor;border-radius:4px;color:inherit;text-decoration:none;opacity:.75}'
            '.langsw a[aria-current]{opacity:1;background:#fff;color:#482a7a}</style>')


# Sicherheit: keine Inline-Skripte (Content-Security-Policy script-src 'self'). Seiten-Skripte werden beim Bauen
# in eigene Dateien ausgelagert; Sprachumschalter und Besucherzähler stehen in src/site/assets/site.js.
# Dieselbe Richtlinie steht zusätzlich (mit frame-ancestors) als HTTP-Header in src/site/.htaccess.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")
CSP_META = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'


def ver(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()[:10]


SITE_JS = f'<script src="/assets/site.js?v={ver(SRC / "site/assets/site.js")}" defer></script>'


def auslagern(text, lang, page):
    """Inline-<script>-Blöcke nach /<lang>/<seite>.js auslagern (weitere: <seite>-2.js …)."""
    n = 0

    def rep(m):
        nonlocal n
        n += 1
        name = page.rsplit('.', 1)[0] + ('' if n == 1 else f'-{n}') + '.js'
        body = m.group(1).strip() + '\n'
        (OUT / lang / name).write_text(body, encoding='utf-8')
        return f'<script src="{name}?v={hashlib.sha256(body.encode()).hexdigest()[:10]}"></script>'
    text = re.sub(r'<script>(.*?)</script>', rep, text, flags=re.S)
    assert not re.search(r'<script(?![^>]*\bsrc=)', text), f'{lang}/{page}: Inline-Skript übrig'
    assert not re.search(r'<[^>]*\son[a-z]+\s*=', text), f'{lang}/{page}: Inline-Ereignis (on…=) im HTML'
    return text


# KI-Chat checki (src/site/checki.js, checki.css, checki.php): schwebender Knopf auf allen übersetzten Seiten
CHECKI_HEAD = (f'<link rel="stylesheet" href="/checki.css?v={ver(SRC / "site/checki.css")}">'     # ?v= erzwingt nach Änderungen die neue Datei statt der aus dem Browser-Cache
               f'<script src="/checki.js?v={ver(SRC / "site/checki.js")}" defer></script>')


# Eigenwerbung (Marc, 2026-12-10): reiner Text-Link, selbst gehostet, ohne Tracking/Drittanbieter-Skripte.
AD = {'lb': ('Annonce', 'https://news24.lu', 'news24.lu', 'Aktualitéit aus Lëtzebuerg, all Dag.'),
      'de': ('Anzeige', 'https://news24.lu', 'news24.lu', 'Nachrichten aus Luxemburg, jeden Tag.'),
      'fr': ('Publicité', 'https://journal24.lu', 'journal24.lu', 'L’actualité du Luxembourg, chaque jour.')}


def ad_html(lang):
    lab, url, name, txt = AD[lang]
    return (f'<aside class="pc-ad" aria-label="{lab}" style="max-width:1100px;margin:18px auto;padding:0 max(5vw,16px)">'
            f'<a href="{url}" target="_blank" rel="sponsored noopener" style="display:flex;gap:10px;align-items:center;'
            f'border:1px solid #ddd5ea;border-radius:6px;padding:10px 14px;text-decoration:none;color:inherit;font:15px/1.4 system-ui,sans-serif">'
            f'<small style="font-size:11px;text-transform:uppercase;letter-spacing:.05em;opacity:.6">{lab}</small>'
            f'<b style="color:#482a7a">{name}</b><span>{html.escape(txt)}</span></a></aside>\n')


def render(text, page, lang):
    T = strings(page.rsplit('.', 1)[0], lang)
    missing = set()

    def tr(m):
        k = m.group(1)
        if k not in T:
            missing.add(k)
        return html.escape(T.get(k, k), quote=True)
    text = re.sub(r'\{\{t:([\w.-]+)\}\}', tr, text)
    text = text.replace('{{lang}}', lang).replace('{{langswitch}}', langswitch(page, lang))
    text = re.sub(r'\{\{ifpage:([\w.-]+)\}\}(.*?)\{\{/ifpage\}\}', lambda m: m.group(2) if m.group(1) in PAGES else '', text, flags=re.S)
    text = re.sub(r'\{\{link:([\w.-]+)\}\}', lambda m: m.group(1) if m.group(1) in PAGES else '../' + m.group(1), text)
    text = text.replace('/*I18N*/null', json.dumps(T, ensure_ascii=False).replace('</', '<\\/'))
    alt = ''.join(f'<link rel="alternate" hreflang="{l}" href="https://parteicheck.lu/{l}/{page}">' for l in LANGS)
    text = text.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + CSP_META, 1)
    assert CSP_META in text, page
    text = text.replace('</head>', alt + '\n' + SITE_JS + '\n' + CHECKI_HEAD + '\n</head>', 1)
    text = re.sub(r'(<footer\b)', lambda m: ad_html(lang) + m.group(1), text, count=1)
    text = auslagern(text, lang, page)
    if missing:
        print(f'  {lang}/{page}: {len(missing)} Schlüssel fehlen:', ', '.join(sorted(missing))[:300])
    return text


# ---------- Daten
d = json.loads((SRC / 'data/stammdaten.json').read_text(encoding='utf-8'))
d['quellen'] = json.loads((SRC / 'data/quellen.json').read_text(encoding='utf-8'))
d['positionen'] = json.loads((SRC / 'data/positionen.json').read_text(encoding='utf-8'))
d['koalition'] = json.loads((SRC / 'data/koalition.json').read_text(encoding='utf-8'))
for a in d['koalition']:
    for i in a['items']:
        t = next(t for t in d['themen'] if t['id'] == i['thema'])
        assert set(i['instrumente']) <= {x['id'] for x in t['instrumente']}, (a['id'], i['zitat'][:40])
qids = {q['id'] for q in d['quellen']}
for p in d['positionen']:
    t = next(t for t in d['themen'] if t['id'] == p['thema'])
    assert p['quelle'] in qids, p['id']
    assert set(p['instrumente']) <= {i['id'] for i in t['instrumente']}, p['id']
data_js = json.dumps(d, ensure_ascii=False).replace('</', '<\\/')
# Stammdaten für Unterseiten (Platzhalter /*STAMM*/null): Parteien, Themen mit Stichworten, Legislaturen
stamm_js = json.dumps({k: d[k] for k in ('parteien', 'themen', 'legislaturen', 'herausgeber')}, ensure_ascii=False).replace('</', '<\\/')

# ---------- Seiten je Sprache
tpl = (SRC / 'template.html').read_text(encoding='utf-8').replace('/*DATA*/null', data_js)
site = SRC / 'site'
for lang in LANGS:
    (OUT / lang).mkdir(exist_ok=True)
    (OUT / lang / 'index.html').write_text(render(tpl, 'index.html', lang), encoding='utf-8')
    for page in sorted(PAGES - {'index.html'}):
        quelle = (site / ALIAS.get(page, page)).read_text(encoding='utf-8')
        if page in ALIAS:
            quelle = re.sub(r'/\*RUBRIK\*/"[\w-]+"', '"' + page.rsplit('.', 1)[0] + '"', quelle)
        (OUT / lang / page).write_text(render(quelle.replace('/*STAMM*/null', stamm_js), page, lang), encoding='utf-8')

# ---------- Statisches
shutil.copy(SRC / 'logo.png', OUT / 'logo.png')
(OUT / 'data').mkdir(exist_ok=True)   # Programmaussagen auch als Datei, z. B. für stemmcheck.html
for n in ('positionen', 'quellen', 'stammdaten'):
    shutil.copy(SRC / 'data' / f'{n}.json', OUT / 'data' / f'{n}.json')
(OUT / 'robots.txt').write_text('User-agent: *\nAllow: /\nDisallow: /intern/\nDisallow: /z.php\nDisallow: /checki.php\nDisallow: /data/checki/\nDisallow: /data/chd/petitionen_namen.json\nSitemap: https://parteicheck.lu/sitemap.xml\n')
if site.exists():
    for p in site.iterdir():
        if p.is_dir():
            shutil.copytree(p, OUT / p.name, dirs_exist_ok=True)
        elif p.name not in PAGES:
            shutil.copy(p, OUT / p.name)


def redirect(page):
    return f'''<!DOCTYPE html><html lang="lb"><head><meta charset="utf-8"><title>Parteicheck</title>
<meta name="robots" content="noindex"><link rel="canonical" href="https://parteicheck.lu/{DEFAULT}/{page}">
{CSP_META}
<script src="/assets/weiter.js?v={ver(SRC / 'site/assets/weiter.js')}"></script>
<meta http-equiv="refresh" content="0; url={DEFAULT}/{page}"></head>
<body><p><a href="lb/{page}">Lëtzebuergesch</a> · <a href="de/{page}">Deutsch</a> · <a href="fr/{page}">Français</a></p></body></html>'''


# Suchkorpus für checki, nach dem Kopieren von src/site/data (Reden, Gemeinden, Statistik) und neben data/chd aus dem täglichen Import
stand = checki_korpus.build(SRC, OUT, d)
print('checki-Korpus:', ', '.join(f'{k} {v}' for k, v in sorted(stand.items())))

for page in PAGES:
    (OUT / page).write_text(redirect(page), encoding='utf-8')
urls = [f'https://parteicheck.lu/{l}/{p}' for p in sorted(PAGES) for l in LANGS]
(OUT / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                 + ''.join(f'<url><loc>{u}</loc></url>\n' for u in urls) + '</urlset>\n')
print(len(d['positionen']), 'Positionen,', len(PAGES), 'Seiten x', len(LANGS), 'Sprachen ->', OUT)
