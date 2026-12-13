"""Organisationen und Parteien: python3 pipeline/gewerkschaften_import.py <site-ordner> [--rubrik gewerkschaften|wirtschaft] [--max N]

Zählt, wie oft Gewerkschaften (Rubrik gewerkschaften) bzw. Wirtschaftsverbände und Kammern (Rubrik wirtschaft)
gemeinsam mit Parteien auftreten, sie treffen, loben oder kritisieren.
Quellen (src/data/<rubrik>_quellen.json), für alle Parteien nach denselben Regeln:
  1. Mitteilungen der Organisationen (WordPress-Schnittstelle, RSS oder Sitemap), in denen eine Partei genannt wird.
  2. Mitteilungen der Parteien, in denen eine dieser Organisationen genannt wird.
  3. Register (data/register/eintraege.json aus register_import.py): Treffen mit Fraktionen der Chamber
     und mit Ministern (Partei des Ministers laut src/data/register_quellen.json).

Jede Fundstelle wird einmal von Claude (Haiku) eingestuft: je genannte Partei eine Art
  gemeinsam | treffen | lob | kritik | neutral
und ein eigener Begründungssatz (de/fr/lb). Gespeichert werden nur Titel, Datum, Link und diese Einstufung,
kein Text der Quelle. Ohne ANTHROPIC_API_KEY bleiben neue Fundstellen offen und werden beim nächsten Lauf
eingestuft. robots.txt wird beachtet.

Ausgabe: <site>/data/<rubrik>/meldungen.json + seite.json (wächst; eingestufte Fundstellen werden nie neu gelesen)
"""
import base64, datetime, hashlib, html, json, os, pathlib, re, sys, time, unicodedata
import urllib.request, urllib.parse, urllib.robotparser

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else ROOT / 'site'
RUBRIK = sys.argv[sys.argv.index('--rubrik') + 1] if '--rubrik' in sys.argv else 'gewerkschaften'
OUT = SITE / f'data/{RUBRIK}/meldungen.json'
CFG = json.loads((ROOT / f'src/data/{RUBRIK}_quellen.json').read_text(encoding='utf-8'))
PARTEISEITEN = json.loads((ROOT / 'src/data/gewerkschaften_quellen.json').read_text(encoding='utf-8'))['parteiseiten']
ORG_WORT = {'gewerkschaften': 'Gewerkschaft', 'wirtschaft': 'Wirtschaftsverband bzw. Kammer'}[RUBRIK]
UA = 'Mozilla/5.0 (compatible; parteicheck-gewerkschaften/1.0; +https://parteicheck.lu)'
MODELL = 'claude-haiku-5-5'
MAX_NEU = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 400   # Einstufungen je Lauf
MAX_SEK = 1500
ARTEN = ['gemeinsam', 'treffen', 'lob', 'kritik', 'neutral']
PARTEI_IDS = ['piraten', 'csv', 'dp', 'lsap', 'adr', 'greng', 'lenk', 'kpl', 'fokus', 'konservativ']
START = time.time()

# Gleiche Erkennung wie die Presserevue (pipeline/presse_import.py)
PARTEIEN = [
    ('piraten', r'\bPirat(?:en|e|epartei|ePartei|enpartei|es?)\b|\bParti [Pp]irate\b|\bPiratepartei\b|\bPirate Party\b'),
    ('csv', r'\bCSV\b|\bChr[eë]schtlech[- ]?[Ss]ozial|\bChristlich[- ]?[Ss]oziale[n]? Volkspartei\b|\bParti chrétien[- ]social\b'),
    ('dp', r'\bDP\b|\bDemokratesch Partei\b|\bDemokratische[n]? Partei\b|\bParti démocratique\b|\bDemocratic Party\b'),
    ('lsap', r'\bLSAP\b|\bPOSL\b|\bSozialistesch Aarbechterpartei\b|\bSozialistische[n]? Arbeiterpartei\b|\bParti ouvrier socialiste\b'),
    ('greng', r'\b[dD][eé]i [gG]r[eé]ng\b|\bles Verts\b|\bLuxembourg Greens\b|\bGr[eé]ng(?:en)?\b(?=[^.]{0,40}(?:Partei|parti|Fraktioun|Fraktion|député|Abgeordn|Minist))'),
    ('adr', r'\bADR\b|\bAlternativ Demokratesch Reformpartei\b|\bAlternative Demokratische Reformpartei\b'),
    ('lenk', r'\b[dD][eé]i [lL][eé]nk\b|\bla Gauche\b(?=[^.]{0,40}(?:Luxemb|parti|député))'),
    ('kpl', r'\bKPL\b|\bKommunistesch Partei\b|\bKommunistische[n]? Partei Luxemburgs\b|\bParti communiste\b'),
    ('fokus', r'\bPartei Fokus\b|\bparti Fokus\b|\bFokus\b(?=[^.]{0,60}(?:Partei|parti|party|Kartheiser))'),
    ('konservativ', r'\b[dD][eé]i [kK]onservativ\b|\bDie Konservativen\b|\bles Conservateurs\b'),
]
PARTEIEN_RE = [(p, re.compile(r)) for p, r in PARTEIEN]
GEW = CFG.get('organisationen') or CFG['gewerkschaften']
GEW_RE = [(g['id'], re.compile(g['muster'])) for g in GEW]
LOG = []


def log(*a):
    s = ' '.join(str(x) for x in a)
    LOG.append(s); print(s, flush=True)


# ---------------------------------------------------------------- Abruf mit robots.txt
_ROBOTS = {}


def erlaubt(url):
    p = urllib.parse.urlsplit(url)
    key = f'{p.scheme}://{p.netloc}'
    if key not in _ROBOTS:
        rp = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(key + '/robots.txt', headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                rp.parse(r.read(200_000).decode('utf-8', 'replace').splitlines())
        except urllib.error.HTTPError as e:
            rp.parse([] if e.code >= 400 else ['User-agent: *', 'Disallow: /'])
        except Exception:
            rp = None                       # nicht erreichbar: get() scheitert ohnehin
        _ROBOTS[key] = rp
    rp = _ROBOTS[key]
    return rp is None or rp.can_fetch(UA, url)


def get(url, n=8_000_000, roh=False, timeout=30):
    if not erlaubt(url):
        raise PermissionError('robots.txt verbietet ' + url)
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
    for i in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read(n)
                return (b, dict(r.headers)) if roh else b.decode('utf-8', 'replace')
        except urllib.error.HTTPError:
            raise
        except Exception:
            if i:
                raise
            time.sleep(4)


def text(x):
    x = html.unescape(re.sub(r'<[^>]+>', ' ', html.unescape(x or '')))
    return re.sub(r'\s+', ' ', x).strip()


def datum(s):
    from email.utils import parsedate_to_datetime
    s = (s or '').strip()
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))
        except Exception:
            m = re.search(r'(\d{4}-\d{2}-\d{2})', s)
            return m.group(1) if m else ''
    return d.date().isoformat()


def hid(*xs):
    return hashlib.sha1('|'.join(xs).encode()).hexdigest()[:12]


# ---------------------------------------------------------------- Quellen lesen
def wp_endpunkte(base):
    """Beitrags-Endpunkte einer WordPress-Seite: posts + eigene Typen wie communiques/news/press."""
    j = json.loads(get(base.rstrip('/') + '/wp-json/', n=20_000_000))
    out = []
    for r in j.get('routes', {}):
        m = re.fullmatch(r'/wp/v2/([a-z0-9_-]+)', r)
        if m and (m.group(1) == 'posts' or re.search(r'communiq|press|news|actu|aktu|nouvel|comunic|artic|artikel|beitrag|blog|medien|positio|stellung', m.group(1))):
            out.append(base.rstrip('/') + '/wp-json' + r)
    return out


def wp(q, nach):
    eps = q.get('api') or wp_endpunkte(q['base'])
    items = []
    for ep in eps:
        try:
            items += wp_ep(ep, nach)
        except Exception as e:
            log(f'  {ep}: Fehler', repr(e)[:120])
        log(f'  {ep}: {len(items)} Beiträge bisher')
    return items


def wp_ep(ep, nach):
    items = []
    if True:
        seite = 1
        while True:
            par = {'per_page': 100, 'page': seite, '_fields': 'id,date,link,title,content', 'orderby': 'date', 'order': 'desc'}
            if nach:
                par['after'] = nach + 'T00:00:00'
            u = ep + '?' + urllib.parse.urlencode(par)
            try:
                d = json.loads(get(u))
            except urllib.error.HTTPError as e:
                if e.code == 400 and seite > 1:
                    break                                   # Seite hinter dem Ende
                raise
            if not isinstance(d, list) or not d:
                break
            for x in d:
                items.append({'t': text(x.get('title', {}).get('rendered', '')), 'u': x.get('link', ''),
                              'd': (x.get('date') or '')[:10], 'x': text(x.get('content', {}).get('rendered', ''))})
            if len(d) < 100:
                break
            seite += 1
            time.sleep(1)
    return items


def rss(q, nach):
    feeds = list(q.get('feeds') or [])
    if not feeds:
        h = get(q['base'])
        for m in re.finditer(r'<link[^>]+type="application/(?:rss|atom)\+xml"[^>]*>', h):
            if (hr := re.search(r'href="([^"]+)"', m.group(0))) and 'comments' not in hr.group(1):
                feeds.append(urllib.parse.urljoin(q['base'], html.unescape(hr.group(1))))
    import xml.etree.ElementTree as ET
    items = []
    for f in feeds[:3]:
        try:
            root = ET.fromstring(re.sub(r'^[^<]+', '', get(f)).encode())
        except Exception as e:
            log('  Feed', f, 'Fehler', repr(e)[:120]); continue
        for it in root.iter():
            tag = it.tag.rsplit('}', 1)[-1]
            if tag not in ('item', 'entry'):
                continue
            k = {c.tag.rsplit('}', 1)[-1]: c for c in it}
            link = k['link'].get('href') or k['link'].text if 'link' in k else ''
            d = datum((k.get('pubDate') or k.get('published') or k.get('updated') or k.get('date') or ET.Element('x')).text)
            x = ' '.join(text(k[n].text) for n in ('description', 'summary', 'encoded', 'content') if n in k and k[n].text)
            if not nach or d >= nach:
                items.append({'t': text(k['title'].text if 'title' in k else ''), 'u': (link or '').strip(), 'd': d, 'x': x})
        log(f'  Feed {f}: {len(items)} Beiträge')
    return items


def sitemap(q, nach, muster):
    """Rückfall ohne Schnittstelle/Feed: Sitemap-Adressen, deren Pfad einen gesuchten Namen enthält
    (z. B. /entrevue-mat-der-aleba/). Titel und Text werden erst zur Einstufung von der Seite geholt."""
    base = q['base'].rstrip('/')
    start = [base + '/sitemap.xml', base + '/sitemap_index.xml', base + '/wp-sitemap.xml']
    try:
        start = re.findall(r'(?im)^sitemap:\s*(\S+)', get(base + '/robots.txt')) + start
    except Exception:
        pass
    gesehen, offen, items, n_url, beispiel = set(), list(dict.fromkeys(start)), [], 0, []
    while offen and len(gesehen) < 60:
        u = offen.pop(0)
        if u in gesehen:
            continue
        gesehen.add(u)
        try:
            x = get(u)
        except Exception:
            continue
        for blk in re.findall(r'(?s)<(?:url|sitemap)>(.*?)</(?:url|sitemap)>', x):
            loc = html.unescape((re.search(r'<loc>\s*([^<]+?)\s*</loc>', blk) or [None, ''])[1])
            lm = (re.search(r'<lastmod>([^<]+)</lastmod>', blk) or [None, ''])[1]
            if not loc:
                continue
            if '<sitemap>' in x and loc.endswith('.xml') or re.search(r'sitemap[^/]*\.xml', loc):
                if not re.search(r'(?:categor|tag-|post_tag|author|user|media|image|attachment)', loc):
                    offen.append(loc)
                continue
            n_url += 1
            if len(beispiel) < 3 and n_url % 50 == 1:
                beispiel.append(loc)
            pfad = urllib.parse.unquote(urllib.parse.urlsplit(loc).path).replace('-', ' ')
            d = datum(lm) or (re.search(r'/(\d{4})/(\d{2})/(\d{2})/', loc) and '-'.join(re.search(r'/(\d{4})/(\d{2})/(\d{2})/', loc).groups())) or ''
            if muster.search(pfad) and (not nach or not d or d >= nach):
                items.append({'t': '', 'u': loc, 'd': d, 'x': ''})
    log(f'  Sitemap {base}: {len(gesehen)} Dateien ({", ".join(list(gesehen)[:4])}), {n_url} Adressen, {len(items)} passend; Beispiel: {beispiel[:3]}')
    return items


SLUG_GEW = re.compile(r'(?i)\b(?:ogbl|lcgb|cgfp|aleba|fncttfel|landesverband|syprolux|gewerkschaft\w*|syndicat\w*|syndikat\w*)\b') if RUBRIK == 'gewerkschaften' else \
    re.compile(r'(?i)\b(?:uel|fedil|abbl|horesca|clc|alfi|chambre (?:de commerce|des metiers|immobiliere)|handelskammer|handwierkerkummer|patronat|entreprises|federation des artisans|bauerenzentral)\b')
SLUG_PART = re.compile(r'(?i)\b(?:pirat\w*|csv|dp|lsap|adr|greng|gr[eé]ng|lenk|l[eé]nk|kpl|fokus|partis?|fraktioun|fraktion|groupe parlementaire)\b')


def lesen(q, nach, art=''):
    if q['typ'] == 'wp':
        return wp(q, nach)
    if q['typ'] == 'rss':
        return rss(q, nach)
    return sitemap(q, nach, SLUG_GEW if art == 'partei' else SLUG_PART)


# ---------------------------------------------------------------- Einstufung (Claude)
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['relevant', 'beziehungen'],
          'properties': {
              'relevant': {'type': 'boolean', 'description': 'false, wenn keine Beziehung zwischen Organisation und Partei vorkommt (z. B. Namensgleichheit, reine Aufzählung)'},
              'beziehungen': {'type': 'array', 'items': {
                  'type': 'object', 'additionalProperties': False,
                  'required': ['gewerkschaft', 'partei', 'art', 'grund_de', 'grund_fr', 'grund_lb'],
                  'properties': {
                      'gewerkschaft': {'type': 'string', 'enum': [g['id'] for g in GEW]},
                      'partei': {'type': 'string', 'enum': PARTEI_IDS},
                      'art': {'type': 'string', 'enum': ARTEN},
                      'grund_de': {'type': 'string', 'description': 'ein sachlicher Satz in eigenen Worten, max. 25 Wörter, kein Zitat'},
                      'grund_fr': {'type': 'string'}, 'grund_lb': {'type': 'string'}}}}}}

REGELN = """Du stufst eine Veröffentlichung nach festen, für alle Parteien gleichen Regeln ein. Partei-IDs:
piraten (Piratepartei), csv, dp, lsap, adr, greng (déi gréng), lenk (déi Lénk), kpl, fokus, konservativ (déi Konservativ).
Organisationen ({wort}), IDs: {gew}. "Union des syndicats OGBL-LCGB" zählt für ogbl UND lcgb.
Im Schema steht das Feld "gewerkschaft" für die Organisation.

Für jedes Paar Organisation × Partei, das im Text tatsächlich in Beziehung steht, genau eine Art:
- gemeinsam: gemeinsame Mitteilung, gemeinsame Aktion oder gemeinsame Forderung genau dieser Organisation und dieser Partei.
  NICHT gemeinsam: Wahlforen, Hearings, Rundtischgespräche oder Feiern, zu denen mehrere Parteien eingeladen sind (= treffen),
  und Bündnisse, in denen viele Organisationen nur mitunterzeichnen, ohne dass die Organisation mit der Partei auftritt (= neutral).
- treffen: Treffen/Unterredung/Austausch zwischen beiden (ohne klares Lob oder klare Kritik).
- lob: die Organisation äußert sich zustimmend zu Position, Vorschlag oder Handeln der Partei.
- kritik: die Organisation kritisiert Position, Vorschlag oder Handeln der Partei.
- neutral: Partei nur sachlich erwähnt (z. B. Aufzählung, Wahlprüfsteine aller Parteien ohne Wertung).
Nur ausdrücklich genannte Parteien (Name oder Kürzel, auch "die LSAP-Fraktion"). Kritik an "der Regierung" oder
einem Minister zählt NICHT für eine Partei, außer die Partei wird selbst genannt. Sind Lob und Kritik gemischt,
nimm die überwiegende Haltung. Begründung: ein neutraler Satz in eigenen Worten (kein wörtliches Zitat),
auf Deutsch, Französisch und Luxemburgisch.
"""


def seitentext(h):
    """Grober Haupttext einer HTML-Seite (nur für die Einstufung, wird nicht gespeichert)."""
    h = re.sub(r'(?is)<(script|style|nav|header|footer|aside|form)\b.*?</\1>', ' ', h)
    m = re.search(r'(?is)<(article|main)\b.*?</\1>', h)
    return text(m.group(0) if m else h)[:8000]


def einstufen(client, f):
    gew = ', '.join(f"{g['id']} ({g['name']})" for g in GEW)
    if f['typ'] == 'register':
        raise ValueError
    if not f.get('x'):
        h = get(f['u'])
        f['x'] = seitentext(h)
        if not f.get('t'):
            m = (re.search(r'(?is)<h1\b[^>]*>(.*?)</h1>', h) or re.search(r'(?is)<meta[^>]+property="og:title"[^>]+content="([^"]+)"', h)
                 or re.search(r'(?is)<title>(.*?)</title>', h))
            f['t'] = text(m.group(1))[:300] if m else f['u']
        if not f.get('d'):
            m = re.search(r'(?i)"datePublished"\s*:\s*"([^"]+)"|property="article:published_time"[^>]+content="([^"]+)"', h)
            f['d'] = datum(next(g for g in m.groups() if g)) if m else ''
    inhalt = (f"Quelle: {f['quelle_name']}\nDatum: {f['d']}\nTitel: {f['t']}\nLink: {f['u']}\n"
              f"Im Text erkannt – Organisationen: {', '.join(f['g'])}; Parteien: {', '.join(f['p'])}\n\nText:\n{f['x'][:6000]}")
    r = client.beta.messages.create(
        model=MODELL, max_tokens=3000,
        betas=['server-side-fallback-2026-07-01'], fallbacks='default',
        output_config={'format': {'type': 'json_schema', 'schema': SCHEMA}},
        system=REGELN.format(gew=gew, wort=ORG_WORT),
        messages=[{'role': 'user', 'content': inhalt}])
    if r.stop_reason != 'end_turn':
        raise RuntimeError(f'stop_reason {r.stop_reason}')
    return json.loads(next(b.text for b in r.content if b.type == 'text')), r.model


# ---------------------------------------------------------------- Hauptlauf
def main():
    alt = json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {}
    meld = {m['id']: m for m in alt.get('meldungen', [])}
    offen = {o['id']: o for o in alt.get('offen', [])}          # gefunden, noch nicht eingestuft (mit Text)
    gesehen = set(alt.get('gesehen', []))                        # geprüft, ohne Beziehung
    bis = alt.get('bis', {})                                     # je Quelle: neuestes Datum
    status = {}
    # Regel 'gemeinsam' verschärft (2026-12-13): Einträge mit vielen Parteien neu einstufen
    for i in [i for i, m in meld.items() if m['typ'] not in ('register', 'minister') and not m.get('v') and len({b['p'] for b in m['b'] if b['a'] == 'gemeinsam'}) >= 3]:
        m = meld.pop(i)
        offen[i] = {'id': i, 'q': m['q'], 'quelle_name': m.get('qn', ''), 'typ': m['typ'], 't': m['t'], 'u': m['u'], 'd': m['d'],
                    'g': m['g'], 'p': sorted({b['p'] for b in m['b']})}
    for i in [i for i, m in meld.items() if m['q'].endswith('-sitemap') and len(m['t']) < 15]:
        m = meld.pop(i)                           # Titel war nur der Seitenname: neu einstufen
        offen[i] = {'id': i, 'q': m['q'], 'quelle_name': m.get('qn', ''), 'typ': m['typ'], 't': '', 'u': m['u'], 'd': m['d'],
                    'g': m['g'], 'p': sorted({b['p'] for b in m['b']})}

    def kandidat(qid, qname, art_quelle, it, eigen):
        if not it['u'] or (not it['d'] and it['x']) or re.search(r'(?i)revue-de-presse|press-review|presseschau|pressespiegel', it['u']):
            return
        i = hid(qid, it['u'])
        if i in meld or i in gesehen or i in offen:
            return
        if not it['t'] and not it['x']:          # aus der Sitemap: Pfad passte, Text folgt bei der Einstufung
            offen[i] = {'id': i, 'q': qid, 'quelle_name': qname, 'typ': art_quelle, 't': '', 'u': it['u'], 'd': it['d'],
                        'g': [eigen] if art_quelle == 'gewerkschaft' else [], 'p': [eigen] if art_quelle == 'partei' else []}
            return
        roh = it['t'] + ' ' + it['x']
        ps = [p for p, r in PARTEIEN_RE if r.search(roh)]
        gs = [g for g, r in GEW_RE if r.search(roh)]
        if art_quelle == 'gewerkschaft':
            gs = sorted(set(gs) | {eigen})
        else:
            ps = sorted(set(ps) | {eigen})
        if not ps or not gs or (art_quelle == 'partei' and not [g for g, r in GEW_RE if r.search(roh)]) \
                or (art_quelle == 'gewerkschaft' and not [p for p, r in PARTEIEN_RE if r.search(roh)]):
            gesehen.add(i); return
        offen[i] = {'id': i, 'q': qid, 'quelle_name': qname, 'typ': art_quelle, 't': it['t'][:300], 'u': it['u'], 'd': it['d'],
                    'g': gs, 'p': ps, 'x': it['x'][:6000]}

    # 1. Gewerkschaften
    for g in GEW:
        for n, q in enumerate(g['quellen'] + [{'typ': 'sitemap', 'base': g['url']}]):
            qid = f"{g['id']}-{q['typ']}"
            log(f"{g['name']} ({q['typ']})")
            try:
                its = lesen(q, bis.get(qid), 'gewerkschaft')
                for it in its:
                    kandidat(qid, g['name'], 'gewerkschaft', it, g['id'])
                if [it for it in its if it['d']]:
                    bis[qid] = max(it['d'] for it in its if it['d'])
                status[qid] = {'ok': True, 'n': len(its)}
                if its:
                    break                  # weitere Arten nur als Rückfall
            except Exception as e:
                status[qid] = {'ok': False, 'fehler': repr(e)[:160]}
                log('  Fehler', repr(e)[:160])
    # 2. Parteien
    for s in PARTEISEITEN:
        for typ in ('wp', 'rss', 'sitemap'):
            qid = f"partei-{s['partei']}-{typ}"
            log(f"Partei {s['partei']} ({typ})")
            try:
                its = lesen({'typ': typ, 'base': s['base']}, bis.get(qid), 'partei')
                for it in its:
                    kandidat(qid, s['base'].split('//')[1].removeprefix('www.'), 'partei', it, s['partei'])
                if [it for it in its if it['d']]:
                    bis[qid] = max(it['d'] for it in its if it['d'])
                status[qid] = {'ok': True, 'n': len(its)}
                if its:
                    break
            except Exception as e:
                status[qid] = {'ok': False, 'fehler': repr(e)[:160]}
                log('  Fehler', repr(e)[:160])

    log(f'Offen zur Einstufung: {len(offen)}')
    client = None
    if os.environ.get('ANTHROPIC_API_KEY'):
        try:
            import anthropic
            client = anthropic.Anthropic()
        except Exception as e:
            log('Paket anthropic fehlt', repr(e)[:100])
    else:
        log('Kein ANTHROPIC_API_KEY: Einstufung übersprungen')

    neu = 0
    # 3. Register (Chamber + Minister) aus register_import.py: bei jedem Lauf neu zusammenstellen
    rf = SITE / 'data/register/eintraege.json'
    if rf.exists():
        ids = {g['id'] for g in GEW}
        for i in [i for i, m in meld.items() if m['typ'] in ('register', 'minister')]:
            del meld[i]
        for e in json.loads(rf.read_text(encoding='utf-8'))['eintraege']:
            gs = sorted({o['id'] for o in e['o'] if o['id'] in ids})
            if not gs or not e['p']:
                continue
            i = hid('reg', e['id'])
            meld[i] = {'id': i, 'q': 'chd-register' if e['q'] == 'chamber' else 'gouv-register',
                       'qn': 'Chambre des Députés' if e['q'] == 'chamber' else 'Gouvernement',
                       'typ': 'register' if e['q'] == 'chamber' else 'minister', 't': '', 'u': e['u'], 'd': e['d'], 'g': gs, 'abg': e['amt'],
                       'b': [{'g': g, 'p': p, 'a': 'treffen', 'w_de': e['w_de'], 'w_fr': e['w_fr'], 'w_lb': e['w_lb']} for g in gs for p in e['p']]}
        status['register'] = {'ok': True, 'n': sum(1 for m in meld.values() if m['typ'] in ('register', 'minister'))}
    if client:
        # 4. Mitteilungen einstufen (neueste zuerst)
        for f in sorted(offen.values(), key=lambda o: o['d'], reverse=True):
            if neu >= MAX_NEU or time.time() - START > MAX_SEK:
                break
            try:
                e, mod = einstufen(client, f)
            except Exception as ex:
                log('  Einstufung', f['u'], repr(ex)[:120]); continue
            neu += 1
            del offen[f['id']]
            if not f.get('d'):
                gesehen.add(f['id']); continue
            bez = [b for b in e['beziehungen'] if b['partei'] in PARTEI_IDS]
            if not e['relevant'] or not bez:
                gesehen.add(f['id']); continue
            meld[f['id']] = {'id': f['id'], 'v': 2, 'q': f['q'], 'qn': f['quelle_name'], 'typ': f['typ'], 't': f['t'], 'u': f['u'], 'd': f['d'],
                             'g': sorted({b['gewerkschaft'] for b in bez}),
                             'b': [{'g': b['gewerkschaft'], 'p': b['partei'], 'a': b['art'],
                                    'w_de': b['grund_de'], 'w_fr': b['grund_fr'], 'w_lb': b['grund_lb']} for b in bez]}
    log(f'Eingestuft in diesem Lauf: {neu}, noch offen: {len(offen)}, Meldungen gesamt: {len(meld)}')

    OUT.parent.mkdir(parents=True, exist_ok=True)
    out = {'stand': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M'),
           'modell': MODELL,
           'rubrik': RUBRIK,
           'gewerkschaften': [{k: g[k] for k in ('id', 'name', 'voll', 'url', 'farbe')} for g in GEW],
           'quellen_status': status,
           'meldungen': sorted(meld.values(), key=lambda m: (m['d'], m['id']), reverse=True),
           # offene Fundstellen ohne Quelltext speichern (Datei ist öffentlich); Text wird zur Einstufung neu geholt
           'offen': [{k: v for k, v in o.items() if k != 'x'} for o in sorted(offen.values(), key=lambda o: o['d'], reverse=True)],
           'gesehen': sorted(gesehen), 'bis': bis}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    # Für die Seite ohne Volltexte der offenen Fundstellen
    seite = dict(out, offen=len(offen))
    for k in ('gesehen', 'bis'):
        seite.pop(k)
    (OUT.parent / 'seite.json').write_text(json.dumps(seite, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')


if __name__ == '__main__':
    main()
