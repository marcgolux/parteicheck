"""Petitionen an die Chamber seit 2006.

Quellen:
  1. Open Data (data.public.lu, Satz 102 „liste-des-petitions“, CC0), Stand März 2025: Grundbestand
  2. petitiounen.lu (Chamber; Wiedergabe nicht kommerziell mit Quellenangabe erlaubt): alles danach und
     Status/Unterschriften älterer Petitionen. src/data/petitionen_stand.json.gz ist der volle Abzug vom
     30.12.2026; der tägliche Lauf holt die neuesten Seiten und reihum einige ältere (der Server ist langsam).

Schreibt
  <OUT>/petitionen.json            Liste ohne Langtexte (für Übersicht, Diagramme, Suche)
  <OUT>/petitionen/<nr//100>.json  Ziel und Begründung je Petition (lädt die Seite erst beim Aufklappen)

Personendaten: petitiounen.lu nennt die Einreicher mit Namen. Die Namen werden NICHT gespeichert (öffentliches
Repo) und nicht ausgegeben, nur Vereinsnamen. Die Auswertung „wie oft reichen dieselben Personen ein“
(src/data/petitionen_einreicher.json) enthält nur Anzahlen; neu berechnen: petitionen_import.py --abzug (voller Abzug, rund 45 Minuten).
Unterschriftenlisten werden nicht abgerufen.
Themen: Stichworte der Themenseiten (themen) und feinere Anliegen (src/data/petitionen_anliegen.json).
"""
import collections, csv, gzip, io, json, pathlib, re, sys, time, unicodedata, urllib.parse, urllib.request, datetime

API = 'https://data.public.lu/api/1/datasets/liste-des-petitions/'
MAXTXT = 3000
WEB = 'https://www.petitiounen.lu/petition-web-back-for-front/petitions'
SEITE = 20            # Petitionen je Abruf (größere Seiten laufen auf dem Server in Zeitüberschreitungen)
NEUESTE = 14          # Seiten der neuesten Petitionen je Lauf (rund 7 Monate)
AELTERE = 8           # dazu reihum ältere Seiten (Statusänderungen)
ZEITBUDGET = 420      # Sekunden je Lauf
VERSION = 3
DATEN = pathlib.Path(__file__).resolve().parent.parent / 'src' / 'data'
STAMM = pathlib.Path(__file__).resolve().parent.parent / 'src' / 'data' / 'stammdaten.json'

# Status der Chamber → kurze Schlüssel für die Seite
STATUS = {
    'CLOTUREE': 'abgeschlossen', 'IRRECEVABLE': 'unzulaessig', 'RECLASSEE': 'umgewandelt',
    'RECLASSE_IRRECEVABLE': 'unzulaessig', 'RECEVABLE': 'zulaessig', 'SEUIL_NON_ATTEINT': 'schwelle_nein',
    'RECLASSEE_SEUIL_NON_ATTEINT': 'schwelle_nein', 'SEUIL_ATTEINT': 'schwelle_ja', 'RETIREE': 'zurueckgezogen',
    'SIGNATURE_EN_COURS': 'laeuft', 'EN_ATTENTE_DE_SIGNATURE': 'laeuft', 'EN_ATTENTE_DE_RESULTATS': 'auszaehlung',
    'SEUIL_ATTEINT_APRES_DEBAT': 'schwelle_ja', 'EN_EXAMEN_RECEVABILITE': 'laeuft', 'DEPOSEE': 'laeuft', 'A_ACTIVER': 'laeuft',
    'RECLASSEE_IRRECUE': 'umgewandelt', 'RECEVABLE_RECLASSEE_IRRECUE': 'umgewandelt',
}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'parteicheck-import'}), timeout=300) as r:
        return r.read()


def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFD', (s or '').lower()) if unicodedata.category(c) != 'Mn')


def sauber(s):
    s = (s or '').replace('\\u2019', '’').replace('\\u2018', '‘').replace('\\u201c', '“').replace('\\u201d', '”')
    s = re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m.group(1), 16)), s)
    return re.sub(r'[ \t]+', ' ', re.sub(r'\s*\n\s*', '\n', s)).strip()


def zahl(s):
    s = re.sub(r'\D', '', s or '')
    return int(s) if s else 0


def datum(s):
    m = re.match(r'(\d\d)/(\d\d)/(\d{4})', s or '')
    return f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else ''


def themen_regeln():
    try:
        st = json.loads(STAMM.read_text(encoding='utf-8'))
    except Exception:
        return []
    return [(t['id'], [' ' + norm(w).strip() for w in t.get('stichworte_fr', []) + t.get('stichworte_rede', []) if len(norm(w).strip()) >= 3])
            for t in st.get('themen', [])]


def anliegen_regeln():
    """[(id, Muster)]: jede Alternative gilt am Wortanfang; ein Leerzeichen am Ende verlangt das ganze Wort."""
    d = json.loads((DATEN / 'petitionen_anliegen.json').read_text(encoding='utf-8'))
    return [(a[0], re.compile('(?<= )(?:' + re.sub(r'(^|\|) ', r'\1', a[5]) + ')')) for a in d['anliegen']]


def wortform(titel):
    return ' ' + re.sub(r'[^a-z0-9]+', ' ', norm(titel)) + ' '


# sehr weite Anliegen: gelten nur, wenn kein genaueres passt (z. B. „Smartphones in der Schule“ zählt nicht zum Schulsystem)
AUFFANG = {'schule_allg', 'arbeitsrecht', 'verwaltung'}


def zuordnen(liste):
    """Themen und Anliegen aus dem Titel (nur der Anfang: manche Titel enthalten den ganzen Petitionstext)."""
    regeln, anl = themen_regeln(), anliegen_regeln()
    for x in liste:
        t, kurz = wortform(x[2]), wortform(x[2][:220])
        a = [i for i, m in anl if m.search(kurz)]
        genau = [i for i in a if i not in AUFFANG]
        if 'steuerklassen' in genau:
            genau = [i for i in genau if i != 'steuern_allg']
        x[9:] = [[i for i, ws in regeln if any(w in t for w in ws)], genau or a]


def zusammen(gruppen):
    """Öffentliche Petitionen, die die Schwelle verfehlen, werden als einfache Petition neu eingetragen (gleiche
    Nummer, zweite Zeile). Je Nummer eine Petition: Unterschriften und Datum der öffentlichen, Status aus dem Verlauf."""
    liste, texte = [], {}
    for nr, rs in gruppen.items():
        rs = sorted((dict(r) for r in rs), key=lambda x: x['datum'])
        pub = next((x for x in rs if x['typ'] == 'PUB'), None)
        r = pub or rs[0]
        st = r['status']
        if len(rs) > 1 and pub and st not in ('SEUIL_ATTEINT', 'SEUIL_ATTEINT_APRES_DEBAT', 'IRRECEVABLE'):
            st = 'RECLASSEE'
        for x in rs:
            for k in ('ziel', 'grund', 'verein'):
                r[k] = r[k] or x[k]
        liste.append([nr, r['datum'], sauber(r['titel']), 'oeffentlich' if r['typ'] == 'PUB' else 'ordentlich',
                      STATUS.get(st, st.lower()), r['online'], r['papier'], sauber(r['verein'])[:160], r['land'], [], []])
        z, b = sauber(r['ziel'])[:MAXTXT], sauber(r['grund'])[:MAXTXT]
        if z or b:
            texte[nr] = {'z': z, 'b': b}
    return liste, texte


def opendata(res):
    gruppen = {}
    for r in csv.DictReader(io.StringIO(get(res['url']).decode('utf-8-sig'))):
        nr = zahl(r.get('PETITION_NBR'))
        if nr:
            gruppen.setdefault(nr, []).append({
                'datum': datum(r.get('FILING_DATE')), 'titel': r.get('OFFICIAL_TITLE'), 'typ': r.get('TYPE'),
                'status': (r.get('STATUS') or '').strip(), 'online': zahl(r.get('SIGN_NBR_ELECTRONIC')), 'papier': zahl(r.get('SIGN_NBR_PAPER')),
                'verein': (r.get('ASSOCIATION_NAME') or '').strip(), 'land': (r.get('RESIDENCY_COUNTRY') or '').strip()[:2],
                'ziel': (r.get('GOAL') or '').strip(), 'grund': (r.get('MOTIVATION') or '').strip()})
    return zusammen(gruppen)


def seite(n):
    q = urllib.parse.urlencode({'page': n, 'size': SEITE, 'language': 'FR', 'petitionGroup': 'ALL_PETITIONS', 'count': 'false', 'sort': 'number,desc'})
    with urllib.request.urlopen(urllib.request.Request(WEB + '?' + q, headers={'User-Agent': 'parteicheck-import', 'Accept': 'application/json'}), timeout=60) as r:
        d = json.loads(r.read())
    return d['content'], d.get('totalPages') or 0


def verein(p):
    """Reicht eine Vereinigung ein, steht ihr Name in lastName und die handelnde Person in associationName."""
    n = (p.get('lastName') or '').strip()
    return n if (p.get('associationName') or '').strip() and not (p.get('firstName') or '').strip() and wortform(n).strip() else ''


def ohne_name(text, p):
    """Manche unterschreiben im Text: eigenen Namen und E-Mail-Adressen durch […] ersetzen."""
    v, n = (p.get('firstName') or '').strip(), (p.get('lastName') or '').strip()
    text = re.sub(r'[\w.+-]+@[\w-]+\.[\w.]+', '[…]', text or '')
    if len(v) > 1 and len(n) > 1:
        v, n = (r'[\s-]+'.join(map(re.escape, re.split(r'[\s-]+', x))) for x in (v, n))
        text = re.sub(rf'\b(?:{v}[\s,]+{n}|{n}[\s,]+{v})\b', '[…]', text, flags=re.I)
    return text


def webgruppen(eintraege):
    """Antwortzeilen → Gruppen je Nummer. Namen von Personen fallen hier weg."""
    g = {}
    for p in eintraege:
        if p.get('number') and p.get('status') != 'SUPPRIMEE':
            g.setdefault(int(p['number']), {})[p['id']] = {
                'datum': (p.get('depositDate') or '')[:10], 'titel': p.get('officialTitle') or p.get('initialTitle') or '', 'typ': p.get('type'),
                'status': p.get('status') or '', 'online': p.get('electronicalSignatureCount') or 0, 'papier': p.get('paperSignatureCount') or 0,
                'verein': verein(p), 'land': '', 'ziel': ohne_name(p.get('purpose'), p), 'grund': ohne_name(p.get('motivation'), p)}
    return {nr: list(d.values()) for nr, d in g.items()}


def petitiounen(heute):
    """Neueste Seiten und reihum einige ältere. Eine Nummer kann über zwei Seiten verteilt sein (zwei Zeilen):
    angeschnittene Nummern am Rand eines Seitenblocks werden nicht übernommen."""
    ende = time.monotonic() + ZEITBUDGET
    fertig = []
    erste, gesamt = seite(0)
    alt = max(1, gesamt - NEUESTE)
    start = NEUESTE + (heute.toordinal() * (AELTERE - 1)) % alt
    for block in (range(0, NEUESTE), range(start, min(gesamt, start + AELTERE))):
        zeilen, voll = [], True
        for n in block:
            if time.monotonic() > ende:
                voll = False
                break
            try:
                zeilen += erste if n == 0 else seite(n)[0]
            except Exception as e:
                print('  Seite', n, 'nicht geladen:', e)
                voll = False
                break
        g = webgruppen(zeilen)
        if g:
            if block.start > 0:
                g.pop(max(g))
            if g and not (voll and block.stop >= gesamt):
                g.pop(min(g))
        fertig.append(g)
    return {**fertig[1], **fertig[0]}


def einreicher(eintraege):
    """Wie oft reichen dieselben Personen ein? Nur Anzahlen, keine Namen. Unzulässige Petitionen nennt
    petitiounen.lu ohne Namen, sie fehlen hier."""
    je, sig, ohne = collections.Counter(), collections.Counter(), 0
    for nr, rs in sorted(je_nummer(eintraege).items()):
        r = next((x for x in rs if x.get('type') == 'PUB'), rs[0])
        if any((x.get('associationName') or '').strip() for x in rs):
            continue                        # Vereinigung, siehe vereine()
        name = wortform(f"{r.get('firstName') or ''} {r.get('lastName') or ''}").strip()
        if r.get('anonymous') or not r.get('lastName') or not name:
            ohne += 1
            continue
        k = ' '.join(sorted(name.split()))
        je[k] += 1
        sig[k] += (r.get('electronicalSignatureCount') or 0) + (r.get('paperSignatureCount') or 0)
    stufen = [(1, 1), (2, 2), (3, 4), (5, 9), (10, 19), (20, 9999)]
    return {'personen': len(je), 'petitionen': sum(je.values()), 'ohne_namen': ohne, 'hoechstens': max(je.values(), default=0),
            'stufen': [[a, b, sum(a <= n <= b for n in je.values()), sum(n for n in je.values() if a <= n <= b),
                        sum(sig[k] for k, n in je.items() if a <= n <= b)] for a, b in stufen]}


def vereine(liste):
    """Vereinigungen mit mehreren Petitionen (Schreibweisen mit und ohne „asbl“ zusammengefasst)."""
    n, titel = collections.Counter(), {}
    for x in liste:
        k = re.sub(r' (a s b l|asbl|sarl( s)?|fodp)(?= )', '', wortform(x[7])).strip()
        if k:
            n[k] += 1
            titel.setdefault(k, x[7])
    return [[titel[k], c] for k, c in n.most_common() if c > 1]


def je_nummer(eintraege):
    g = {}
    for p in eintraege:
        if p.get('number'):
            g.setdefault(int(p['number']), {})[p['id']] = p
    return {nr: list(d.values()) for nr, d in g.items()}


def lies(datei):
    try:
        return json.loads(datei.read_text(encoding='utf-8'))
    except Exception:
        return {}


def run(out):
    out = pathlib.Path(out)
    ziel = out / 'petitionen.json'
    alt = lies(ziel)
    liste, texte = {}, {}
    if alt.get('version') == VERSION:
        liste = {x[0]: x for x in alt['petitionen']}
        for f in (out / 'petitionen').glob('*.json'):
            texte.update({int(k): v for k, v in lies(f).items()})
        quelle = {k: alt.get(k, '') for k in ('quelle', 'quelle_stand')}
    else:
        # Erstaufbau: Open Data, darüber der Abzug von petitiounen.lu
        res = sorted([r for r in json.loads(get(API))['resources'] if r['format'] == 'csv'], key=lambda r: r['last_modified'])[-1]
        l, texte = opendata(res)
        liste = {x[0]: x for x in l}
        quelle = {'quelle': res['url'], 'quelle_stand': res['last_modified'][:10]}
        with gzip.open(DATEN / 'petitionen_stand.json.gz', 'rt', encoding='utf-8') as f:
            st = json.load(f)
        for x in st['petitionen']:
            uebernehmen(liste, x)
        texte.update({int(k): v for k, v in st['texte'].items()})
        quelle['web_stand'] = st['stand']
    web_stand = quelle.get('web_stand') or alt.get('web_stand', '')
    try:
        l, t = zusammen(petitiounen(datetime.date.today()))
        for x in l:
            uebernehmen(liste, x)
        texte.update(t)
        if l:
            web_stand = datetime.date.today().isoformat()
        print('petitiounen.lu:', len(l), 'Petitionen aktualisiert')
    except Exception as e:
        print('petitiounen.lu nicht erreichbar, Bestand bleibt:', e)
    schreiben(out, sorted(liste.values(), key=lambda x: (x[1], x[0]), reverse=True), texte, {**quelle, 'web_stand': web_stand})


def uebernehmen(liste, x):
    a = liste.get(x[0])
    if a:
        x[8] = x[8] or a[8]                 # Wohnsitzland gibt es nur in Open Data
        x[7] = x[7] or a[7]
        if x[5] + x[6] == 0:
            x[5], x[6] = a[5], a[6]
    liste[x[0]] = x


def schreiben(out, liste, texte, kopf):
    zuordnen(liste)
    a = json.loads((DATEN / 'petitionen_anliegen.json').read_text(encoding='utf-8'))
    (out / 'petitionen').mkdir(parents=True, exist_ok=True)
    bloecke = {}
    for nr in sorted(texte):
        bloecke.setdefault(nr // 100, {})[str(nr)] = texte[nr]
    for blk, d in bloecke.items():
        (out / 'petitionen' / f'{blk}.json').write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    daten = [x[1] for x in liste if x[1]]
    (out / 'petitionen.json').write_text(json.dumps({
        'version': VERSION, **kopf, 'stand': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
        'von': min(daten, default=''), 'bis': max(daten, default=''),
        'felder': ['nr', 'datum', 'titel', 'typ', 'status', 'sig_online', 'sig_papier', 'verein', 'land', 'themen', 'anliegen'],
        'gruppen': a['gruppen'], 'anliegen': [x[:5] for x in a['anliegen']],
        'einreicher': lies(DATEN / 'petitionen_einreicher.json'), 'vereine': vereine(liste),
        'mit_text': sorted(texte), 'petitionen': liste}, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(len(liste), 'Petitionen,', len(texte), 'mit Text,', sum(bool(x[10]) for x in liste), 'mit Anliegen')


def abzug(eintraege, stand):
    """Voller Abzug (Liste von Antwortzeilen) → src/data/petitionen_stand.json.gz und petitionen_einreicher.json."""
    l, t = zusammen(webgruppen(eintraege))
    b = json.dumps({'stand': stand, 'petitionen': sorted(l), 'texte': {str(k): t[k] for k in sorted(t)}}, ensure_ascii=False, separators=(',', ':')).encode()
    (DATEN / 'petitionen_stand.json.gz').write_bytes(gzip.compress(b, 9, mtime=0))
    (DATEN / 'petitionen_einreicher.json').write_text(json.dumps({'stand': stand, **einreicher(eintraege)}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def abzug_laden():
    zeilen, gesamt = seite(0)
    for n in range(1, gesamt):
        for versuch in range(4):
            try:
                zeilen += seite(n)[0]
                break
            except Exception as e:
                print('Seite', n, e)
                time.sleep(10)
        else:
            raise SystemExit(f'Seite {n} fehlt, Abzug abgebrochen')
        time.sleep(1)
    return zeilen


if __name__ == '__main__':
    if sys.argv[1:] == ['--abzug']:         # rund 45 Minuten
        abzug(abzug_laden(), datetime.date.today().isoformat())
    else:
        run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
