"""Presserevue: python3 pipeline/presse_import.py <site-ordner> [--test]

Liest die Quellen aus src/data/presse_quellen.json (RSS-Feeds, sonst Sitemaps) und die von Hand gepflegten
Einträge aus src/data/presse_manuell.json. Gespeichert werden nur Titel, Datum, Quelle und Link, kein Text
(Leistungsschutzrecht). Der kurze Anrisstext aus dem Feed dient nur der Zuordnung und wird nicht gespeichert.

Ein Artikel kommt in die Revue, wenn er eine Partei oder einen (früheren) Abgeordneten nennt oder eine Gemeinde
zusammen mit einem kommunalpolitischen Begriff. Zuordnung:
  p: Parteien (direkt genannt oder über einen genannten Abgeordneten), a: Abgeordnete (Slug wie abgeordnete.html),
  g: Gemeinden (Slug des französischen Namens wie gemeinden.html).

Ausgabe: <site>/data/presse/artikel.json (wächst mit jedem Lauf; Feeds liefern nur die neuesten Artikel)
"""
import json, re, sys, time, pathlib, hashlib, datetime, unicodedata, html, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'site'
TEST = '--test' in sys.argv
OUT = SITE / 'data/presse/artikel.json'
UA = 'Mozilla/5.0 (compatible; parteicheck-presserevue/1.0; +https://parteicheck.lu)'
NOW = datetime.datetime.now(datetime.timezone.utc)
SITEMAP_TAGE = 3            # aus Sitemaps nur Artikel der letzten Tage
LOG = []
DEBUG = []


def log(*a):
    s = ' '.join(str(x) for x in a)
    LOG.append(s); print(s, flush=True)


def get(url, n=3_000_000, timeout=25, versuche=2):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
    for i in range(versuche):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(n).decode('utf-8', 'replace')
        except urllib.error.HTTPError:
            raise
        except Exception:
            if i + 1 == versuche:
                raise
            time.sleep(5)


def norm(s):
    s = unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'\s+', ' ', s)


def slug(name):
    return re.sub(r'[^a-z0-9]+', '-', norm(name)).strip('-')


def text(x):
    """HTML/Entities entfernen."""
    x = html.unescape(re.sub(r'<[^>]+>', ' ', html.unescape(x or '')))
    return re.sub(r'\s+', ' ', x).strip()


def datum(s):
    s = (s or '').strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))
        except Exception:
            m = re.match(r'(\d{4}-\d{2}-\d{2})', s)
            if not m:
                return None
            d = datetime.datetime.fromisoformat(m.group(1))
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.astimezone(datetime.timezone.utc)


def lname(el):
    return el.tag.rsplit('}', 1)[-1]


def child(el, *names):
    for c in el:
        if lname(c) in names:
            return c
    return None


def xml(body):
    body = re.sub(r'^[^<]+', '', body)       # BOM, Leerzeilen vor <?xml
    return ET.fromstring(body.encode('utf-8'))


# ---------------------------------------------------------------- Quellen lesen
def rss(url):
    root = xml(get(url))
    out = []
    for it in root.iter():
        if lname(it) not in ('item', 'entry'):
            continue
        t = child(it, 'title')
        l = child(it, 'link')
        link = (l.get('href') if l is not None and l.get('href') else (l.text if l is not None else '')) or ''
        if not link and (g := child(it, 'guid')) is not None and (g.text or '').startswith('http'):
            link = g.text
        d = child(it, 'pubDate', 'published', 'updated', 'date')
        desc = child(it, 'description', 'summary')
        cats = [text(c.text or c.get('term') or '') for c in it if lname(c) in ('category',)]
        prem = child(it, 'premium')      # Mediahuis-Feeds: <premium>true|false</premium>
        out.append({'prem': prem is not None and (prem.text or '').strip().lower() == 'true', 't': text(t.text if t is not None else ''), 'u': link.strip(), 'd': datum(d.text if d is not None else ''),
                    'x': text(desc.text if desc is not None else '')[:600] + ' ' + ' '.join(cats), 'k': cats})
    return out


def rss_entdecken(seite):
    """Feed-Adressen von einer Übersichtsseite (z. B. L'essentiel 'flux-rss')."""
    h = get(seite)
    base = seite
    urls = []
    for m in re.finditer(r'href=["\']([^"\']+)["\']', h):
        u = urllib.parse.urljoin(base, html.unescape(m.group(1))).split('#')[0]
        if re.search(r'rss|feed', u, re.I) and u != seite and urllib.parse.urlparse(u).netloc.endswith(urllib.parse.urlparse(seite).netloc.split('.', 1)[-1]):
            urls.append(u)
    urls = list(dict.fromkeys(urls))
    log('   entdeckt:', len(urls), urls[:12])
    # Politik/Luxemburg-Feeds bevorzugen, sonst die ersten
    pri = [u for u in urls if re.search(r'politi|luxem|national|news|actu|une', u, re.I)]
    return (pri or urls)[:6]


def sitemap(url, tage, tiefe=0):
    """Artikel-URLs mit Datum aus einer Sitemap; Sitemap-Index: nur die neuesten Teil-Sitemaps."""
    root = xml(get(url, 40_000_000))
    grenze = NOW - datetime.timedelta(days=tage)
    if lname(root) == 'sitemapindex' and tiefe < 2:
        subs = []
        for s in root:
            loc = child(s, 'loc'); lm = child(s, 'lastmod')
            if loc is not None:
                subs.append((datum(lm.text if lm is not None else ''), loc.text.strip()))
        neu = [u for d, u in subs if d and d >= grenze]
        if not neu:   # ohne lastmod: Teil-Sitemaps mit Beitrags-/Artikelbezug, letzte zuerst
            neu = [u for d, u in subs if re.search(r'post|article|artikel|news|beitr', u, re.I)][-3:] or [u for d, u in subs][-2:]
        neu = [u for u in neu if not re.search(r'categor|tag|author|page|taxonom|user|show|episode|podcast|video|image', u, re.I)][:6]
        out = []
        for u in neu:
            try:
                out += sitemap(u, tage, tiefe + 1)
            except Exception as e:
                log('   Teil-Sitemap Fehler', u, e)
        return out
    out = []
    for s in root:
        loc = child(s, 'loc')
        if loc is None:
            continue
        d = None; t = ''
        for c in s.iter():
            n = lname(c)
            if n in ('lastmod', 'publication_date') and c.text:
                d = datum(c.text) if n == 'publication_date' or d is None else d
            if n == 'title' and c.text:
                t = text(c.text)
        if (d and d >= grenze) or d is None:
            out.append({'u': loc.text.strip(), 'd': d, 't': t, 'x': ''})
    datiert = [a for a in out if a['d']]
    if datiert:
        return datiert
    # ohne Datumsangaben: die zuletzt gelisteten Artikel-URLs (Startseiten/Rubriken überspringen)
    return [a for a in out if urllib.parse.urlparse(a['u']).path.strip('/').count('/') >= 1 or len(urllib.parse.urlparse(a['u']).path) > 30][-40:]


def seitenkopf(u):
    """Titel und Beschreibung aus dem <head> einer Artikelseite (nur Meta-Angaben)."""
    voll = get(u, 400_000)
    h = voll[:voll.find('</head>')] if '</head>' in voll else voll

    def meta(*names):
        for n in names:
            m = re.search(r'<meta[^>]+(?:property|name)=["\']' + re.escape(n) + r'["\'][^>]*content=["\']([^"\']*)', h, re.I) \
                or re.search(r'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']' + re.escape(n) + r'["\']', h, re.I)
            if m:
                return text(m.group(1))
        return ''
    t = meta('og:title', 'twitter:title') or text((re.search(r'<title>(.*?)</title>', h, re.S) or [None, ''])[1])
    d = datum(meta('article:published_time', 'og:updated_time'))
    if not d and (m := re.search(r'<time[^>]+datetime=["\']([^"\']+)', voll)):
        d = datum(m.group(1))
    return re.sub(r'\s*\|\s*Chambre des Députés.*$', '', t), meta('og:description', 'description'), d


def teaser(seite, muster):
    """Artikel-Links von einer Übersichtsseite (z. B. chd.lu/fr/actualites, kein Feed vorhanden)."""
    h = get(seite)
    urls = [urllib.parse.urljoin(seite, html.unescape(m.group(1))) for m in re.finditer(r'<a [^>]*href=["\']([^"\']+)["\'][^>]*class=["\']([^"\']*)["\']', h)
            if re.search(muster, m.group(2)) and '-dossier' not in m.group(2)]
    return [{'u': u, 'd': None, 't': '', 'x': ''} for u in dict.fromkeys(urls)]


# ---------------------------------------------------------------- Zuordnung
PARTEIEN = [
    ('piraten', r'\bPirat(?:en|e|epartei|ePartei|enpartei|es?)\b|\bParti [Pp]irate\b|\bPiratepartei\b|\bPirate Party\b'),
    ('csv', r'\bCSV\b|\bChr[eë]schtlech[- ]?[Ss]ozial|\bChristlich[- ]?[Ss]oziale[n]? Volkspartei\b|\bParti chrétien[- ]social\b'),
    ('dp', r'\bDP\b|\bDemokratesch Partei\b|\bDemokratische[n]? Partei\b|\bParti démocratique\b|\bDemocratic Party\b'),
    ('lsap', r'\bLSAP\b|\bPOSL\b|\bSozialistesch Aarbechterpartei\b|\bSozialistische[n]? Arbeiterpartei\b|\bParti ouvrier socialiste\b'),
    ('greng', r'\b[dD][eé]i [gG]r[eé]ng\b|\bGr[eé]ng(?:en)?\b|\bles Verts\b|\bLuxembourg Greens\b'),
    ('adr', r'\bADR\b|\bAlternativ Demokratesch Reformpartei\b|\bAlternative Demokratische Reformpartei\b'),
    ('lenk', r'\b[dD][eé]i [lL][eé]nk\b|\bLénk\b|\bla Gauche\b(?=[^.]{0,40}(?:Luxemb|parti|député))'),
    ('kpl', r'\bKPL\b|\bKommunistesch Partei\b|\bKommunistische[n]? Partei Luxemburgs\b'),
    ('fokus', r'\bFokus\b(?=[^.]{0,60}(?:Partei|parti|party|Fernand|Kartheiser|Marc Ruppert|Lénk|Wahl|élection|Chamber))|\bPartei Fokus\b|\bparti Fokus\b'),
    ('konservativ', r'\b[dD][eé]i [kK]onservativ\b|\bDie Konservativen\b|\bles Conservateurs\b'),
]
PARTEIEN_RE = [(p, re.compile(r)) for p, r in PARTEIEN]
# Jugendorganisationen: zählen für die Mutterpartei, werden aber eigens gekennzeichnet (Feld j)
JUGEND = [
    ('piraten', r'\bJonk Piraten\b|\bJunge Piraten\b|\bJeunes Pirates\b|\bYoung Pirates\b'),
    ('csv', r'\bCSJ\b|\bChr[eë]schtlech[- ]Sozial Jugend\b'),
    ('dp', r'\bJDL\b|\bJonk Demokraten\b|\bJeunes Démocrates\b|\bJunge Demokraten\b'),
    ('lsap', r'\bJSL\b|\bJonk Sozialisten\b|\bJeunesses? [Ss]ocialistes?\b|\bJunge Sozialisten\b'),
    ('greng', r'\b[dD][eé]i [jJ]onk [gG]r[eé]ng\b|\bJonk Gr[eé]ng\b|\bJeunes Verts\b'),
    ('adr', r'\b[aA]drenalin\b(?=[^.]{0,80}(?:ADR|Jugend|jeunes|jonk|Partei|parti))|\bADRenalin\b|\bADR[- ]Jugend\b'),
    ('lenk', r'\b[dD][eé]i [jJ]onk [lL][eé]nk\b|\bJonk L[eé]nk\b'),
    ('kpl', r'\bJCL\b|\bJonk Kommunisten\b|\bJeunesse communiste\b'),
]
JUGEND_RE = [(p, re.compile(r)) for p, r in JUGEND]
GEM_KONTEXT = r'(?:Gemeinde|Gemeng|Gemengerot|Gemeinderat|Gemengerot|Schäffen|Schöffen|commune(?: de| d’| d\')?|conseil communal|collège échevinal|bourgmestre|Buergermeeschter|Bürgermeister(?:in)?|échevin|municipality|mayor|Stad|Ville de|Stadt)'
POLITIK = re.compile(r'Gemengerot|Gemeinderat|Gemengen?rot|conseil communal|conseiller communal|Schäffen|Schöffen|échevin|bourgmestre|Buergermeeschter|Bürgermeister|\bmayor\b|(?:city|municipal|communal) council|councillor|Gemeindebudget|Gemengebudget|budget communal|\bPAG\b|\bPAP\b|Gemengewalen|élections communales|Gemeindewahl|Opposition|Gemengepolitik|Kommunalpolitik|politique communale', re.I)


def lade_personen():
    f = SITE / 'data/chd/abgeordnete.json'
    if not f.exists():
        log('Hinweis: keine Abgeordnetenliste', f); return []
    ps = json.loads(f.read_text(encoding='utf-8'))['personen']
    out = []
    for p in ps:
        name = p['name'].strip()
        teile = name.split()
        if len(teile) < 2:
            continue
        # "Vorname Nachname", auch ohne Akzente; Bindestrich/Leerzeichen gleich
        n = re.escape(norm(name)).replace(r'\-', '[- ]').replace(r'\ ', '[- ]')
        out.append((p['id'], p.get('partei'), re.compile(r'\b' + n + r'\b')))
    # Regierungsmitglieder (src/data/minister.json): voller Name wie oben, zusätzlich „Minister/ministre <Nachname>“,
    # das aber nur, wenn der Artikel in die Amtszeit fällt (MINISTER, ausgewertet in zuordnen)
    ids = {x[0] for x in out}
    MINISTER.clear()
    mf = ROOT / 'src/data/minister.json'
    for m in (json.loads(mf.read_text(encoding='utf-8'))['minister'] if mf.exists() else []):
        n = re.escape(norm(m['name'])).replace(r'\-', '[- ]').replace(r'\ ', '[- ]')
        if m['slug'] not in ids:
            out.append((m['slug'], m.get('partei'), re.compile(r'\b' + n + r'\b')))
        nach = re.escape(norm(m['name'].split(' ', 1)[1])).replace(r'\-', '[- ]').replace(r'\ ', '[- ]')
        zeiten = [(a['von'], a.get('bis') or '9999') for a in m.get('aemter', [])]
        MINISTER.append((m['slug'], m.get('partei'), re.compile(TITEL + nach + r'\b'), zeiten))
    return out


MINISTER = []
TITEL = (r'\b(?:(?:vize|vice)[- ]?)?(?:premier ?)?(?:minister(?:in|s)?|ministre|ministesch|ministere?|staatssekretar(?:in)?|'
         r'secretaire d.etat|premier(?:minister(?:in)?|ministre)?|pm|regierungschef(?:in)?|chef du gouvernement)\s+(?:[a-z-]+ ){0,4}?')


def lade_gemeinden():
    d = json.loads((ROOT / 'src/data/gemeinden_namen.json').read_text(encoding='utf-8'))
    ctx = {norm(x) for x in d['nur_mit_kontext']}
    out = []
    for namen in d['gemeinden']:
        s = slug(namen[0])
        if s == 'esch-sur-alzette':
            namen = namen + ['Esch']
        for n in dict.fromkeys(namen):
            nn = re.escape(norm(n)).replace(r'\-', '[- ]').replace(r'\ ', '[- ]').replace('/', '[/ ]')
            if norm(n) in ctx:
                r = re.compile(r'\b' + norm(GEM_KONTEXT) + r'\s+(?:vun\s+|von\s+|de\s+)?' + nn + r'\b')
            else:
                r = re.compile(r'(?<![\w-])' + nn + r'(?![\w-])')
            out.append((s, r))
    for n in d['stadt_luxemburg']:
        out.append(('luxembourg', re.compile(r'\b' + re.escape(norm(n)).replace(r'\ ', '[- ]') + r'\b')))
    return out


def zuordnen(a, personen, gemeinden):
    roh = a['t'] + ' . ' + a.get('x', '')
    n = norm(roh)
    p = {pid for pid, r in PARTEIEN_RE if r.search(roh)}
    j = {pid for pid, r in JUGEND_RE if r.search(roh)}
    p |= j
    ab = []
    for sid, partei, r in personen:
        if r.search(n):
            ab.append(sid)
            if partei:
                p.add(partei)
    # Regierungsmitglieder mit Amtsbezeichnung + Nachname, nur innerhalb ihrer Amtszeit
    d = a.get('d')
    tag = d.strftime('%Y-%m-%d') if hasattr(d, 'strftime') else None
    if tag:
        treffer = [(sid, partei) for sid, partei, r, zeiten in MINISTER
                   if any(von <= tag <= bis for von, bis in zeiten) and r.search(n)]
        if len(treffer) == 1 and treffer[0][0] not in ab:      # zwei amtierende Minister gleichen Namens: nicht raten
            ab.append(treffer[0][0])
            if treffer[0][1]:
                p.add(treffer[0][1])
    g = sorted({s for s, r in gemeinden if r.search(n)})
    rein = bool(p or ab or (g and POLITIK.search(roh)))
    a['_j'] = sorted(j)
    return rein, sorted(p), sorted(set(ab)), g


def nachzuordnen(x, personen, gemeinden):
    """Gespeicherten Artikel (nur Titel) erneut zuordnen, z. B. nach Erweiterung der Personenlisten; ergänzt nur."""
    try:
        d = datetime.datetime.fromisoformat(x['d']).replace(tzinfo=datetime.timezone.utc)
    except Exception:
        d = None
    _, p, ab, g = zuordnen({'t': x['t'], 'x': '', 'd': d}, personen, gemeinden)
    x['p'] = sorted(set(x['p']) | set(p)); x['a'] = sorted(set(x['a']) | set(ab)); x['g'] = sorted(set(x['g']) | set(g))


# ---------------------------------------------------------------- Textvergleich (Communiqués, Anfragen)
STOP = set('''aber alle als also am an auch auf aus bei bis da das dass de dem den der des die dies doch du ein eine einem einen einer eines er es fir fur für gëtt hat hatte hier ich ihr im in ist ja je kann mat mir mit muss nach net no nur ob oder op sech sei sich sie sind so sou um und uns vu vum vun war was wee wéi wie wird zu zum zur
a au aux avec ce ces cette dans des du elle en est et il ils la le les leur lui mais ne ni nous ont ou par pas plus pour qu que qui sa se ses son sont sur un une vous été être aussi comme entre après avant sans sous
the and for with from that this are was were have has will about into over after
luxembourg luxemburg letzebuerg ministre minister ministere ministerium gouvernement regierung question questions frage parlementaire chambre deputes'''.split())


def worte(t):
    return [w for w in re.findall(r'[a-z0-9]+', norm(t)) if len(w) > 2 and w not in STOP]


def schindeln(t, n=3):
    w = worte(t)
    return {' '.join(w[i:i + n]) for i in range(len(w) - n + 1)}


def tage(a, b):
    return (a - b).total_seconds() / 86400


# ---------------------------------------------------------------- Anfragen (QP)
def lade_fragen():
    f = SITE / 'data/chd/fragen.json'
    if not f.exists():
        return [], {}
    fr = [x for x in json.loads(f.read_text(encoding='utf-8')) if x['datum'] >= '2023-01-01']
    df = {}
    for x in fr:
        x['_w'] = set(worte(x['titel']))
        for w in x['_w']:
            df[w] = df.get(w, 0) + 1
    import math
    idf = {w: math.log(len(fr) / n) for w, n in df.items()}
    return fr, idf


def passende_fragen(a, fragen, idf, presse_idf=None, einzelwort=True):
    """Anfragen mit deutlich gemeinsamen, seltenen Wörtern im Titel, 10 Tage vor bis 45 Tage nach dem Artikel."""
    d = datetime.datetime.fromisoformat(a['d']).date()
    w = set(worte(a['t']))
    tr = []
    for x in fragen:
        dt = (datetime.date.fromisoformat(x['datum']) - d).days
        if not -10 <= dt <= 45:
            continue
        gem = [v for v in w & x['_w'] - QP_ALLGEMEIN if len(v) >= 5 and idf.get(v, 0) >= 4.0 and (presse_idf is None or presse_idf.get(v, 99) >= PRESSE_IDF)]
        sc = sum(idf[v] for v in gem)
        einzeln = einzelwort and len(gem) == 1 and len(gem[0]) >= 8 and sc >= 6.5 and -3 <= dt <= 21
        if presse_idf is not None and gem and max(presse_idf.get(v, 99) for v in gem) < PRESSE_IDF_SELTEN:
            continue      # mindestens ein gemeinsames Wort muss auch in der Presse selten sein
        if (len(gem) >= 2 and sc >= 11) or einzeln:
            tr.append((sc, x, gem))
    tr.sort(key=lambda z: -z[0])
    return [{'nr': x['nr'], 't': x['titel'], 'd': x['datum'], 'au': [slug(n) for n in x['autoren']], 'p': x.get('parteien', []),
             'w': gem[:4]} for sc, x, gem in tr[:3]]


QP_ALLGEMEIN = set('grand duche grande parlement europeen europeenne europeens europaesch europaischen elections election communales communale campagne electorale wahlen gemengewalen gemeindewahlen politique politik national nationale'.split())
PRESSE_IDF = 4.5          # jedes gemeinsame Wort in höchstens ~1 % der Presse-Titel (sonst zu allgemein: „décision“)
PRESSE_IDF_SELTEN = 6.0   # und mindestens eines in höchstens ~0,25 % („LuxLeaks“, „Vignette“), nicht nur ein Thema wie „élections communales“


def presse_idf(titel):
    """Seltenheit der Wörter in Presse-Titeln (idf), damit gemeinsame Wörter mit Anfragen nicht bloß Allerweltswörter sind."""
    import math
    df = {}
    for t in titel:
        for w in set(worte(t)):
            df[w] = df.get(w, 0) + 1
    n = max(len(titel), 1)
    return {w: math.log(n / k) for w, k in df.items()}


# ---------------------------------------------------------------- Regierungs-Communiqués
def communique_treffer(a, comms):
    """Anteil der Wortfolgen (3 Wörter) aus Titel + Anriss des Artikels, die wörtlich im Communiqué (Titel + Anriss) stehen."""
    A = schindeln(a['t'] + ' . ' + a.get('x', ''))
    if len(A) < 8 or not a['d']:
        return None
    best = None
    for c in comms:
        dt = tage(a['d'], c['_d'])
        if not -0.5 <= dt <= 4:
            continue
        sc = len(A & c['_s']) / len(A)
        if sc >= 0.3 and (best is None or sc > best[0]):
            best = (sc, c)
    return best


def kurzhash(u):
    return hashlib.sha1(u.encode()).hexdigest()[:10]


# ---------------------------------------------------------------- Lauf
def main():
    Q = json.loads((ROOT / 'src/data/presse_quellen.json').read_text(encoding='utf-8'))
    alt = json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {'artikel': []}
    INTERN = OUT.parent / 'intern.json'
    it = json.loads(INTERN.read_text(encoding='utf-8')) if INTERN.exists() else {'gesehen': alt.get('gesehen', []), 'basis': alt.get('basis', [])}
    bekannt = {x['u']: x for x in alt['artikel'] if not x.get('hand')}
    gesehen = dict.fromkeys(it.get('gesehen', []))      # schon geprüfte Links ohne Bezug (Sitemaps/Übersichtsseiten nicht erneut abrufen)
    basis = set(it.get('basis', []))                    # Quellen, deren Bestand beim ersten Lauf nur gemerkt wurde
    gezaehlt = {k: dict.fromkeys(v) for k, v in it.get('gezaehlt', {}).items()}   # je Medium: alle gelesenen Artikel (Kurz-Hash)
    comms = [c | {'_d': datum(c['d']), '_s': schindeln(c['t'] + ' . ' + c['x'])} for c in it.get('communiques', [])]
    ueber = {x['u']: x for x in alt.get('uebernahmen', [])}
    personen, gemeinden = lade_personen(), lade_gemeinden()
    fragen, idf = lade_fragen()
    log(f'{len(bekannt)} Artikel bisher, {len(personen)} Personen, {len(gemeinden)} Gemeindenamen, {len(fragen)} Anfragen seit 2023')

    # Regierungs-Communiqués (gouvernement.lu, RSS; nur Titel + Anriss zum Vergleich)
    for u in Q.get('regierung', {}).get('rss', []):
        try:
            for c in rss(u):
                if c['u'] and not any(x['u'] == c['u'] for x in comms) and c['d']:
                    comms.append({'t': c['t'], 'x': c['x'][:600], 'u': c['u'], 'd': c['d'].strftime('%Y-%m-%dT%H:%M'),
                                  '_d': c['d'], '_s': schindeln(c['t'] + ' . ' + c['x'])})
        except Exception as e:
            log('Regierung Fehler', u, e)
    comms = [c for c in comms if c['_d'] >= NOW - datetime.timedelta(days=30)]
    log(f'{len(comms)} Communiqués (30 Tage)')

    neu, status = [], {}
    for q in Q['quellen']:
        pause = q.get('pause', 1)
        roh = []
        fehler = []
        feeds = list(q.get('rss', []))
        if q.get('rss_seite'):
            try:
                feeds += rss_entdecken(q['rss_seite'])
            except Exception as e:
                fehler.append(f'rss_seite: {e}')
        for u in feeds:
            try:
                roh += rss(u)
            except Exception as e:
                fehler.append(f'{u}: {e}')
            time.sleep(pause)
        if q.get('teaser_seite'):
            try:
                roh += teaser(q['teaser_seite'], q['teaser_muster'])
            except Exception as e:
                fehler.append(f'{q["teaser_seite"]}: {e}')
        if not roh:
            for u in q.get('sitemap', []):
                try:
                    roh += sitemap(u, SITEMAP_TAGE)
                except Exception as e:
                    fehler.append(f'{u}: {e}')
                time.sleep(pause)
        # Titel fehlen in normalen Sitemaps: Kopf der Artikelseite lesen (nur neue, begrenzt)
        offen = [a for a in roh if not a['t'] and a['u'] not in bekannt and a['u'] not in gesehen]
        offen.sort(key=lambda a: a['d'] or NOW, reverse=True)
        for a in offen[:q.get('max_seiten', 25)]:
            try:
                a['t'], a['x'], d = seitenkopf(a['u'])
                a['d'] = d or a['d']
                if a['d'] and a['d'] < NOW - datetime.timedelta(days=SITEMAP_TAGE + 4):
                    a['t'] = ''       # alter Artikel aus einer Sitemap ohne Datum: nicht aufnehmen
            except Exception as e:
                fehler.append(f'{a["u"]}: {e}')
            time.sleep(pause)
        # Übersichtsseiten ohne Datum (chd.lu): beim ersten Lauf nur merken, sonst stünden alte Meldungen unter dem heutigen Datum
        erst = q.get('teaser_seite') and q['id'] not in basis
        if erst:
            gesehen.update(dict.fromkeys(a['u'] for a in roh)); basis.add(q['id'])
            roh = [a for a in roh if a['d']]
        for a in offen[:q.get('max_seiten', 25)]:
            gesehen[a['u']] = None
        roh = [a for a in roh if a['t'] and a['u'].startswith('http')]
        roh = list({a['u']: a for a in roh}.values())
        n_rein = 0
        gz = gezaehlt.setdefault(q['id'], {})
        for a in roh:
            h = kurzhash(a['u'])
            erstmals = h not in gz
            gz[h] = None
            # Übernahme eines Regierungs-Communiqués? (alle Artikel, nicht nur politische)
            if TEST and comms:
                A = schindeln(a['t'] + ' . ' + a.get('x', ''))
                if len(A) >= 8 and a['d']:
                    bs = max(((len(A & c['_s']) / len(A), c['t']) for c in comms if -0.5 <= tage(a['d'], c['_d']) <= 4), default=(0, ''))
                    DEBUG.append((round(bs[0], 2), q['id'], a['t'][:60], bs[1][:60]))
            if erstmals and comms and not q.get('alle') and a['u'] not in ueber:
                b = communique_treffer(a, comms)
                if b:
                    sc, c = b
                    ueber[a['u']] = {'q': q['id'], 't': a['t'][:300], 'u': a['u'], 'd': a['d'].strftime('%Y-%m-%dT%H:%M'),
                                     'ct': c['t'][:300], 'cu': c['u'], 'cd': c['d'], 's': round(sc, 2)}
            rein, p, ab, g = zuordnen(a, personen, gemeinden)
            if a['u'] in bekannt:
                continue
            if rein or q.get('alle'):
                d = a['d'] or NOW
                x = {'id': kurzhash(a['u'])[:12], 'q': q['id'], 't': a['t'][:300], 'u': a['u'],
                     'd': d.strftime('%Y-%m-%dT%H:%M'), 'l': q.get('sprache', ''), 'p': p, 'a': ab, 'g': g}
                if a['_j']:
                    x['j'] = a['_j']
                pw = q.get('paywall')
                if pw == 'ja' and not set(a.get('k', [])) & set(q.get('frei_kategorien', [])):
                    x['pw'] = True
                if pw == 'feed' and a.get('prem'):
                    x['pw'] = True
                neu.append(x)
                bekannt[a['u']] = x; n_rein += 1
        status[q['id']] = {'gelesen': len(roh), 'neu': n_rein, 'fehler': fehler[:3]}
        log(f'{q["id"]:12} gelesen {len(roh):4}  neu {n_rein:3}' + (f'  FEHLER {fehler[:2]}' if fehler else ''))
        if TEST:
            for a in roh[:3]:
                log('     ', a['d'].strftime('%F %H:%M') if a['d'] else '-', a['t'][:90])

    # von Hand gepflegte Einträge (z. B. Wort-Gruppe): nur Titel, Datum, Link; 'zuordnung' ergänzt automatisch erfasste Artikel
    mf = ROOT / 'src/data/presse_manuell.json'
    hand = json.loads(mf.read_text(encoding='utf-8')) if mf.exists() else {}
    for m in hand.get('artikel', []):
        a = {'t': m['titel'], 'u': m['url'], 'x': ''}
        _, p, ab, g = zuordnen(a, personen, gemeinden)
        bekannt[m['url']] = {'id': kurzhash(m['url'])[:12], 'q': m['quelle'], 't': m['titel'], 'u': m['url'],
                             'd': m['datum'] + ('' if 'T' in m['datum'] else 'T00:00'), 'l': m.get('sprache', ''),
                             'p': sorted(set(p) | set(m.get('parteien', []))), 'a': sorted(set(ab) | set(m.get('abgeordnete', []))),
                             'g': sorted(set(g) | set(m.get('gemeinden', []))), 'hand': True}
    for z in hand.get('zuordnung', []):
        x = bekannt.get(z['url'])
        if x:
            for k, f in (('p', 'parteien'), ('a', 'abgeordnete'), ('g', 'gemeinden')):
                x[k] = sorted(set(x[k]) | set(z.get(f, [])))
            x['zh'] = True       # Zuordnung von Hand ergänzt

    for x in bekannt.values():
        if not x.get('hand') and x['q'] != 'chd':
            nachzuordnen(x, personen, gemeinden)

    # passende Anfragen für Artikel der letzten 60 Tage (Anfragen kommen oft erst nach dem Artikel)
    if fragen:
        titel = [x['t'] for x in bekannt.values()]
        for af in sorted((OUT.parent / 'archiv').glob('20*.json')):
            titel += [x['t'] for x in json.loads(af.read_text(encoding='utf-8'))['artikel']]
        pidf = presse_idf(titel) if len(titel) >= 1000 else None
        grenze = (NOW - datetime.timedelta(days=60)).strftime('%Y-%m-%d')
        for x in bekannt.values():
            if x['d'] >= grenze and x['q'] != 'chd':
                fq = passende_fragen(x, fragen, idf, pidf)
                if fq:
                    x['qp'] = fq
                    x['pq'] = sorted({pp for f in fq for pp in f['p']} - set(x['p']))
                else:
                    x.pop('qp', None); x.pop('pq', None)

    art = sorted(bekannt.values(), key=lambda x: x['d'], reverse=True)
    ohne = ('id', 'name', 'sprache', 'parteinah', 'paywall')
    quellen = [{k: q[k] for k in ohne if k in q} | ({'eigen': True} if q.get('eigen') else {}) for q in Q['quellen']]
    quellen += [{'id': q['id'], 'name': q['name'], 'url': q['url'], 'ohne_automatik': True} for q in Q.get('ohne_automatik', [])]
    gn = json.loads((ROOT / 'src/data/gemeinden_namen.json').read_text(encoding='utf-8'))['gemeinden']
    namen = {slug(n[0]): [n[0], n[1] if len(n) > 1 else n[0]] for n in gn}
    benutzt = {s for x in art for s in x['g']}
    for u in bekannt:
        gesehen.pop(u, None)
    ue = sorted(ueber.values(), key=lambda x: x['d'], reverse=True)
    res = {'stand': NOW.strftime('%Y-%m-%dT%H:%M'), 'quellen': quellen, 'status': status,
           'gemeinden': {k: v for k, v in namen.items() if k in benutzt},
           'gelesen': {k: len(v) for k, v in gezaehlt.items()}, 'gelesen_seit': it.get('gelesen_seit', NOW.strftime('%Y-%m-%d')),
           'fragen_stand': max((f['datum'] for f in fragen), default=''),
           'uebernahmen': ue, 'artikel': art}
    intern = {'gesehen': list(gesehen)[-6000:], 'basis': sorted(basis), 'gelesen_seit': res['gelesen_seit'],
              'gezaehlt': {k: list(v)[-30000:] for k, v in gezaehlt.items()},
              'communiques': [{k: c[k] for k in ('t', 'x', 'u', 'd')} for c in comms]}
    if TEST:
        log(f'TEST: {len(neu)} neu, {len(art)} gesamt, {len(ue)} Übernahmen')
        for x in neu[:60]:
            log('  ', x['q'], x['d'], x['t'][:80], x['p'], x['a'], x['g'], x.get('j', ''), 'PW' if x.get('pw') else '')
        for x in sorted(DEBUG, reverse=True)[:25]:
            log('  SC', x)
        for x in ue[:30]:
            log('  ÜB', x['s'], x['q'], x['t'][:70], '<=', x['ct'][:70])
        for x in art:
            if x.get('qp'):
                log('  QP', x['t'][:60], [(f['nr'], f['t'][:50], f['w']) for f in x['qp']])
    alt_ohne = {k: v for k, v in alt.items() if k not in ('stand', 'status')}
    neu_ohne = {k: v for k, v in res.items() if k not in ('stand', 'status')}
    if OUT.exists() and not TEST and alt_ohne == neu_ohne:
        log('keine neuen Artikel, Datei unverändert')
    else:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    mf = ROOT / 'src/data/minister.json'
    if mf.exists():
        (OUT.parent / 'minister.json').write_text(json.dumps({'minister': json.loads(mf.read_text(encoding='utf-8'))['minister']},
                                                             ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    INTERN.write_text(json.dumps(intern, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    log(f'{len(neu)} neue Artikel, {len(art)} gesamt -> {OUT}')


if __name__ == '__main__':
    main()
