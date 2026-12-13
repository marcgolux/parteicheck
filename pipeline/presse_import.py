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
        out.append({'t': text(t.text if t is not None else ''), 'u': link.strip(), 'd': datum(d.text if d is not None else ''),
                    'x': text(desc.text if desc is not None else '')[:600] + ' ' + ' '.join(cats)})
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
    return out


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
    ab = []
    for sid, partei, r in personen:
        if r.search(n):
            ab.append(sid)
            if partei:
                p.add(partei)
    g = sorted({s for s, r in gemeinden if r.search(n)})
    rein = bool(p or ab or (g and POLITIK.search(roh)))
    return rein, sorted(p), sorted(set(ab)), g


# ---------------------------------------------------------------- Lauf
def main():
    Q = json.loads((ROOT / 'src/data/presse_quellen.json').read_text(encoding='utf-8'))
    alt = json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {'artikel': []}
    bekannt = {x['u']: x for x in alt['artikel']}
    gesehen = dict.fromkeys(alt.get('gesehen', []))      # schon geprüfte Links ohne Bezug (Sitemaps/Übersichtsseiten nicht erneut abrufen)
    basis = set(alt.get('basis', []))          # Quellen, deren Bestand beim ersten Lauf nur gemerkt wurde
    personen, gemeinden = lade_personen(), lade_gemeinden()
    log(f'{len(bekannt)} Artikel bisher, {len(personen)} Personen, {len(gemeinden)} Gemeindenamen')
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
        n_rein = 0
        for a in roh:
            rein, p, ab, g = zuordnen(a, personen, gemeinden)
            if a['u'] in bekannt:
                continue
            if rein or q.get('alle'):
                d = a['d'] or NOW
                neu.append({'id': hashlib.sha1(a['u'].encode()).hexdigest()[:12], 'q': q['id'], 't': a['t'][:300], 'u': a['u'],
                            'd': d.strftime('%Y-%m-%dT%H:%M'), 'l': q.get('sprache', ''), 'p': p, 'a': ab, 'g': g})
                bekannt[a['u']] = neu[-1]; n_rein += 1
        status[q['id']] = {'gelesen': len(roh), 'neu': n_rein, 'fehler': fehler[:3]}
        log(f'{q["id"]:12} gelesen {len(roh):4}  neu {n_rein:3}' + (f'  FEHLER {fehler[:2]}' if fehler else ''))
        if TEST:
            for a in roh[:4]:
                log('     ', a['d'].strftime('%F %H:%M') if a['d'] else '-', a['t'][:90])

    # von Hand gepflegte Einträge (z. B. Wort-Gruppe): nur Titel, Datum, Link
    mf = ROOT / 'src/data/presse_manuell.json'
    if mf.exists():
        for m in json.loads(mf.read_text(encoding='utf-8')).get('artikel', []):
            a = {'t': m['titel'], 'u': m['url'], 'x': ''}
            _, p, ab, g = zuordnen(a, personen, gemeinden)
            bekannt[m['url']] = {'id': hashlib.sha1(m['url'].encode()).hexdigest()[:12], 'q': m['quelle'], 't': m['titel'], 'u': m['url'],
                                 'd': m['datum'] + ('' if 'T' in m['datum'] else 'T00:00'), 'l': m.get('sprache', ''),
                                 'p': sorted(set(p) | set(m.get('parteien', []))), 'a': sorted(set(ab) | set(m.get('abgeordnete', []))),
                                 'g': sorted(set(g) | set(m.get('gemeinden', []))), 'hand': True}
    art = sorted(bekannt.values(), key=lambda x: x['d'], reverse=True)
    quellen = [{k: q[k] for k in ('id', 'name', 'sprache') if k in q} | ({'eigen': True} if q.get('eigen') else {}) for q in Q['quellen']]
    quellen += [{'id': q['id'], 'name': q['name'], 'url': q['url'], 'ohne_automatik': True} for q in Q['ohne_automatik']]
    gn = json.loads((ROOT / 'src/data/gemeinden_namen.json').read_text(encoding='utf-8'))['gemeinden']
    namen = {slug(n[0]): [n[0], n[1] if len(n) > 1 else n[0]] for n in gn}
    benutzt = {s for x in art for s in x['g']}
    for u in bekannt:
        gesehen.pop(u, None)
    res = {'stand': NOW.strftime('%Y-%m-%dT%H:%M'), 'quellen': quellen, 'status': status, 'basis': sorted(basis), 'gesehen': list(gesehen)[-6000:],
           'gemeinden': {k: v for k, v in namen.items() if k in benutzt}, 'artikel': art}
    if TEST:
        log(f'TEST: {len(neu)} neu, {len(art)} gesamt')
        for x in neu[:40]:
            log('  ', x['q'], x['d'], x['t'][:80], x['p'], x['a'], x['g'])
    if OUT.exists() and not TEST and alt['artikel'] == art and alt.get('gesehen', []) == list(gesehen)[-6000:] and set(alt.get('basis', [])) == basis:
        log('keine neuen Artikel, Datei unverändert'); return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    log(f'{len(neu)} neue Artikel, {len(art)} gesamt -> {OUT}')


if __name__ == '__main__':
    main()
