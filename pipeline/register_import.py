"""Register von Treffen mit Interessenvertretern: python3 pipeline/register_import.py <site-ordner> [--max N]

Liest zwei amtliche Register (src/data/register_quellen.json):
  chamber:  Transparenzregister der Chambre des Députés (PDF, ein Abschnitt je Fraktion, seit 15.9.2025)
  minister: Registre des entrevues der Regierungsmitglieder (PDF, seit 2024)
Die PDFs werden mit pdftotext seitenweise gelesen; jede Seite liest Claude (Haiku) einmal und gibt die Treffen
strukturiert zurück (Cache je Seiteninhalt, darum kosten neue Registerstände nur die neuen Seiten).

Gespeichert werden Datum, Partei (Fraktion bzw. Partei des Ministers), Abgeordnete/Minister (Amtsträger),
Organisationen (Name, Art: gewerkschaft | verband | firma | sonstige, bekannte ID) und ein eigener Satz zum Thema.
Namen von Vertretern der Organisationen werden NICHT gespeichert.

Ausgabe: <site>/data/register/eintraege.json (+ seiten_cache.json)
Wird von gewerkschaften_import.py (Rubriken Gewerkschaften, Wirtschaft) und der Seite firmen.html gelesen.
"""
import datetime, hashlib, html, json, os, pathlib, re, subprocess, sys, tempfile, time, unicodedata, urllib.parse, urllib.request, urllib.robotparser

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else ROOT / 'site'
OUT = SITE / 'data/register'
CFG = json.loads((ROOT / 'src/data/register_quellen.json').read_text(encoding='utf-8'))
# Regierungsmitglieder mit Partei: gemeinsame Liste (auch Presserevue), Felder name, slug, partei (+ aemter)
MINISTER = json.loads((ROOT / 'src/data/minister.json').read_text(encoding='utf-8'))['minister']
ORGS = []
for f in ('gewerkschaften_quellen.json', 'wirtschaft_quellen.json'):
    p = ROOT / 'src/data' / f
    if p.exists():
        d = json.loads(p.read_text(encoding='utf-8'))
        ORGS += [dict(o, kat=d.get('kategorie', 'gewerkschaft')) for o in d.get('organisationen', d.get('gewerkschaften', []))]
ORG_IDS = [o['id'] for o in ORGS]
UA = 'Mozilla/5.0 (compatible; parteicheck-register/1.0; +https://parteicheck.lu)'
MODELL = 'claude-haiku-5-5'
MAX_NEU = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 400
MAX_SEK = 1200
PARTEI_IDS = ['piraten', 'csv', 'dp', 'lsap', 'adr', 'greng', 'lenk', 'kpl', 'fokus', 'konservativ']
START = time.time()


def log(*a):
    print(' '.join(str(x) for x in a), flush=True)


def norm(s):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode().lower()).strip()


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', norm(s)).strip('-')


_ROBOTS = {}


def get(url, n=80_000_000, timeout=90, daten=None):
    p = urllib.parse.urlsplit(url)
    key = f'{p.scheme}://{p.netloc}'
    if key not in _ROBOTS:
        rp = urllib.robotparser.RobotFileParser()
        try:
            with urllib.request.urlopen(urllib.request.Request(key + '/robots.txt', headers={'User-Agent': UA}), timeout=20) as r:
                rp.parse(r.read(200_000).decode('utf-8', 'replace').splitlines())
        except Exception:
            rp = None
        _ROBOTS[key] = rp
    if _ROBOTS[key] is not None and not _ROBOTS[key].can_fetch(UA, url):
        raise PermissionError('robots.txt verbietet ' + url)
    body = urllib.parse.urlencode(daten).encode() if daten else None
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers={'User-Agent': UA}), timeout=timeout) as r:
        return r.read(n)


EXPORT = {}   # Pseudo-URL -> (POST-URL, Formulardaten, Abschnitt, Link für die Seite)


def export_urls(c):
    """Chamber: aktueller Gesamtstand über den PDF-Knopf der Registerseite, je Fraktion ein PDF."""
    e = c.get('export') or {}
    out = []
    for gid, name in (e.get('gruppen') or {}).items():
        u = f"{e['url']}#gruppe={gid}"
        EXPORT[u] = (e['url'], {'downloadOption': gid, 'search': '', 'sort': 'asc'}, name, e.get('link') or e['url'])
        out.append(u)
    return out


def laden(u):
    if u in EXPORT:
        post, daten, _, _ = EXPORT[u]
        b = get(post, daten=daten)
        if not b.startswith(b'%PDF'):
            raise ValueError('kein PDF')
        return b
    return get(u)


def pdfs(art):
    c = CFG[art]
    urls = list(c.get('pdfs', []))
    for s in c.get('seiten', []):
        try:
            h = get(s, n=5_000_000, timeout=30).decode('utf-8', 'replace')
        except Exception as e:
            log('  Seite', s, repr(e)[:100]); continue
        for m in re.finditer(r'href="([^"]*registre[^"]*\.pdf)"', h, re.I):
            urls.append(urllib.parse.urljoin(s, html.unescape(m.group(1))))
    urls = list(dict.fromkeys(urls))
    if art == 'chamber':
        ex = export_urls(c)
        if ex:
            return ex
        urls = [u for u in urls if chamber_ok(u)]
        urls = sorted(urls, key=chamber_datum)[-1:]          # Register ist fortlaufend: neuester Stand reicht
    else:
        # Registerstände der Regierungsmitglieder (nicht der Berater); datierte Stände JJJJMMTT-…: nur der neueste
        urls = [u for u in urls if re.search(r'registre-des-entrevues-(?:membre|ministre)', u)]
        dat = [u for u in urls if re.search(r'/(\d{8})-registre', u)]
        if dat:
            urls = [max(dat, key=lambda u: re.search(r'/(\d{8})-registre', u).group(1))]
    return urls


def chamber_datum(u):
    m = re.search(r'registre-de-transparence-(\d{1,2})[.-]?(\d{2})[.-]?(\d{4})\.pdf$', u)
    return (m.group(3), m.group(2), m.group(1).zfill(2)) if m else ('0',)


def chamber_ok(u):
    """Nur Registerstände (Treffen) ab dem 15.9.2025, keine Merkblätter, Berichte oder die alte Organisationsliste."""
    return chamber_datum(u) >= ('2025', '09', '15')


def seiten(pdf):
    with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
        f.write(pdf); f.flush()
        t = subprocess.run(['pdftotext', '-layout', '-enc', 'UTF-8', f.name, '-'], capture_output=True, timeout=300).stdout.decode('utf-8', 'replace')
    return [s for s in t.split('\f')]


ABSCHNITT = re.compile(r'(?im)^\s*(Groupe politique[^\n]{0,80}|Sensibilit[ée] politique[^\n]{0,60})')

SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['treffen'], 'properties': {'treffen': {'type': 'array', 'items': {
    'type': 'object', 'additionalProperties': False,
    'required': ['datum', 'partei', 'amtstraeger', 'organisationen', 'thema_de', 'thema_fr', 'thema_lb'],
    'properties': {
        'datum': {'type': 'string', 'description': 'JJJJ-MM-TT'},
        'partei': {'type': 'string', 'enum': PARTEI_IDS + [''], 'description': 'Chamber: Fraktion des Abschnitts; Minister-Register: leer lassen'},
        'amtstraeger': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Abgeordnete bzw. Minister (Vor- und Nachname), keine Vertreter der Organisationen'},
        'organisationen': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False, 'required': ['name', 'art', 'id'], 'properties': {
            'name': {'type': 'string', 'description': 'Kurzname der Organisation ohne Rechtsform (z. B. "Ernst & Young" statt "Ernst & Young S.A."), keine Personennamen'},
            'art': {'type': 'string', 'enum': ['gewerkschaft', 'verband', 'firma', 'sonstige'],
                    'description': 'gewerkschaft; verband = Wirtschafts-/Berufsverband oder Kammer; firma = einzelnes Unternehmen (auch Kanzlei, Beratung, Bank); sonstige = NGO, Verein, Behörde, Einzelperson'},
            'id': {'type': 'string', 'enum': ORG_IDS + [''], 'description': 'bekannte ID, sonst leer'}}}},
        'thema_de': {'type': 'string', 'description': 'Thema in eigenen Worten, max. 20 Wörter'},
        'thema_fr': {'type': 'string'}, 'thema_lb': {'type': 'string'}}}}}}


def anweisung(art, abschnitt):
    orgs = '; '.join(f"{o['id']} = {o['name']} ({o.get('voll', '')})" for o in ORGS)
    if art == 'chamber':
        kopf = ('Seite aus dem Transparenzregister der luxemburgischen Chamber. Je Fraktion ein Abschnitt (Groupe politique chrétien-social=csv, '
                'démocratique=dp, socialiste=lsap, ADR=adr, déi gréng=greng, Piraten=piraten, déi Lénk=lenk). '
                f'Abschnitt zu Beginn dieser Seite: {abschnitt or "unbekannt (aus der Seite ablesen)"}.')
    else:
        kopf = 'Seite aus dem Registre des entrevues der luxemburgischen Regierungsmitglieder (Spalte Ministre = Amtsträger; partei leer lassen).'
    return (kopf + ' Gib jede Tabellenzeile (jedes Treffen) zurück, die auf DIESER Seite beginnt; der Text nach "=== Folgeseite ===" dient nur '
            'zum Vervollständigen einer abgeschnittenen letzten Zeile. Leere Tabellen: leere Liste. Bekannte Organisationen: ' + orgs +
            '. "Union des syndicats OGBL et LCGB" = zwei Organisationen ogbl und lcgb.')


def lesen(client, art, abschnitt, seite, folge):
    r = client.beta.messages.create(
        model=MODELL, max_tokens=12000,
        betas=['server-side-fallback-2026-07-01'], fallbacks='default',
        output_config={'format': {'type': 'json_schema', 'schema': SCHEMA}},
        system=anweisung(art, abschnitt),
        messages=[{'role': 'user', 'content': seite[:30000] + '\n=== Folgeseite ===\n' + folge[:1500]}])
    if r.stop_reason != 'end_turn':
        raise RuntimeError(f'stop_reason {r.stop_reason}')
    return json.loads(next(b.text for b in r.content if b.type == 'text'))['treffen']


def im_amt(m, datum):
    return any((a.get('von') or '0000') <= datum <= (a.get('bis') or '9999') for a in m.get('aemter', [])) if m.get('aemter') else True


def minister(name, datum):
    """Name aus dem Register -> (Name, Partei); bei gleichem Nachnamen zählt, wer am Datum im Amt war."""
    n = norm(re.sub(r'(?i)\b(madame|monsieur|m\.|mme)\s+', '', name))
    kand = [m for m in MINISTER if norm(m['name']) == n] or [m for m in MINISTER if norm(m['name']).split()[-1] in n.split()]
    kand = [m for m in kand if im_amt(m, datum)] or kand
    return (kand[0]['name'], kand[0]['partei']) if kand else (name.strip(), '')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cf = OUT / 'seiten_cache.json'
    cache = json.loads(cf.read_text(encoding='utf-8')) if cf.exists() else {}
    client = None
    if os.environ.get('ANTHROPIC_API_KEY'):
        try:
            import anthropic
            client = anthropic.Anthropic()
        except Exception as e:
            log('Paket anthropic fehlt', repr(e)[:100])
    else:
        log('Kein ANTHROPIC_API_KEY: nur vorhandener Cache')
    status, neu, offen = {}, 0, 0
    benutzt = set()
    zeilen, jobs = [], []
    for art in ('chamber', 'minister'):
        try:
            urls = pdfs(art)
        except Exception as e:
            status[art] = {'ok': False, 'fehler': repr(e)[:160]}; continue
        status[art] = {'ok': True, 'pdfs': urls, 'seiten': 0, 'fehler': []}
        for u in urls:
            try:
                ss = seiten(laden(u))
            except Exception as e:
                status[art]['ok'] = False; status[art]['fehler'].append(f'{u}: {e!r}'[:200]); log('  Fehler', u, repr(e)[:120]); continue
            status[art]['seiten'] += len(ss)
            abschnitt = EXPORT[u][2] if u in EXPORT else ''
            for i, s in enumerate(ss):
                if s.strip():
                    k = hashlib.sha1((art + '|' + abschnitt + '|' + s).encode()).hexdigest()[:16]
                    jobs.append((k, art, abschnitt, s, ss[i + 1] if i + 1 < len(ss) else '', u))
                if art == 'chamber' and u not in EXPORT:
                    hs = ABSCHNITT.findall(s)
                    if hs:
                        abschnitt = hs[-1].strip()
            log(f'  {art}: {u} – {len(ss)} Seiten')
    # Neue Seiten parallel lesen (Haiku), Rest beim nächsten Lauf
    fehlend = list({j[0]: j for j in jobs if j[0] not in cache}.values())[:MAX_NEU] if client else []
    if fehlend:
        from concurrent.futures import ThreadPoolExecutor

        def eine(j):
            if time.time() - START > MAX_SEK:
                return j[0], None
            try:
                return j[0], lesen(client, j[1], j[2], j[3], j[4])
            except Exception as e:
                log('  Seite', j[5], repr(e)[:120]); return j[0], None
        with ThreadPoolExecutor(6) as ex:
            for k, r in ex.map(eine, fehlend):
                if r is not None:
                    cache[k] = r; neu += 1
    for k, art, _, _, _, u in jobs:
        if k in cache:
            benutzt.add(k)
            zeilen += [(art, u, z) for z in cache[k]]
        else:
            offen += 1
    # Einträge bauen, doppelte Zeilen (verschiedene Registerstände) zusammenfassen
    eint, unbekannt = {}, {}
    for art, u, z in zeilen:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', z.get('datum', '')) or not z.get('organisationen'):
            continue
        amt, partei = z['amtstraeger'][:8], z.get('partei', '')
        if art == 'minister':
            ms = [minister(a, z['datum']) for a in amt] or [('', '')]
            amt = [m[0] for m in ms]
            parteien = sorted({m[1] for m in ms if m[1]})
            for m in ms:
                if m[0] and not m[1]:
                    unbekannt[m[0]] = unbekannt.get(m[0], 0) + 1
        else:
            parteien = [partei] if partei in PARTEI_IDS else []
        orgs = []
        for o in z['organisationen'][:20]:
            name = re.sub(r'(?i)[,\s]+(s\.?\s?a\.?|s\.?\s?[aà]\.?\s?r\.?\s?l\.?|a\.?\s?s\.?\s?b\.?\s?l\.?|sca|scs|sarl|gmbh|ag|ltd|plc|inc\.?)\s*$', '', o['name']).strip(' ,')
            if name:
                orgs.append({'n': name[:120], 'k': o['art'], 'id': o['id'] if o['id'] in ORG_IDS else '', 's': slug(name)[:60]})
        if not orgs:
            continue
        key = (art, z['datum'], ','.join(sorted(amt)), ','.join(sorted(o['s'] for o in orgs)))
        i = hashlib.sha1('|'.join(key).encode()).hexdigest()[:12]
        if i in eint:
            continue
        eint[i] = {'id': i, 'q': art, 'u': EXPORT[u][3] if u in EXPORT else u, 'd': z['datum'], 'p': parteien, 'amt': amt, 'o': orgs,
                   'w_de': z['thema_de'], 'w_fr': z['thema_fr'], 'w_lb': z['thema_lb']}
    if unbekannt:
        log('Minister ohne Partei (in src/data/minister.json ergänzen):', unbekannt)
    for k in [k for k in cache if k not in benutzt] if all(v.get('ok') for v in status.values()) else []:
        del cache[k]                       # Seiten, die in keinem aktuellen Registerstand mehr vorkommen
    cf.write_text(json.dumps(cache, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    out = {'stand': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M'), 'modell': MODELL,
           'status': status, 'offene_seiten': offen, 'unbekannte_minister': unbekannt,
           'eintraege': sorted(eint.values(), key=lambda e: (e['d'], e['id']), reverse=True)}
    (OUT / 'eintraege.json').write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    log(f'Register: {len(eint)} Treffen, {neu} Seiten neu gelesen, {offen} Seiten offen')


if __name__ == '__main__':
    main()
