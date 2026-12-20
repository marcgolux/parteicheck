"""Petitionen an die Chamber seit 2006 aus Open Data (data.public.lu, Satz 102 „liste-des-petitions“, CC0).

Schreibt
  <OUT>/petitionen.json          Liste ohne Langtexte (für Übersicht, Diagramme, Suche)
  <OUT>/petitionen/<nr//100>.json  Ziel und Begründung je Petition (lädt die Seite erst beim Aufklappen)

Personendaten: Der Satz enthält keine Namen von Einzelpersonen, nur ggf. eine Vereinigung
(Name, Rolle) und das Wohnsitzland. Übernommen werden nur Vereinsname und Land.
Themen: automatisch über die Stichworte der Themenseiten (stichworte_fr + stichworte_rede).
Läuft nur, wenn sich die Quelldatei geändert hat (URL in petitionen.json → quelle).
"""
import csv, io, json, pathlib, re, sys, unicodedata, urllib.request, datetime

API = 'https://data.public.lu/api/1/datasets/liste-des-petitions/'
MAXTXT = 3000
STAMM = pathlib.Path(__file__).resolve().parent.parent / 'src' / 'data' / 'stammdaten.json'

# Status der Chamber → kurze Schlüssel für die Seite
STATUS = {
    'CLOTUREE': 'abgeschlossen', 'IRRECEVABLE': 'unzulaessig', 'RECLASSEE': 'umgewandelt',
    'RECLASSE_IRRECEVABLE': 'unzulaessig', 'RECEVABLE': 'zulaessig', 'SEUIL_NON_ATTEINT': 'schwelle_nein',
    'RECLASSEE_SEUIL_NON_ATTEINT': 'schwelle_nein', 'SEUIL_ATTEINT': 'schwelle_ja', 'RETIREE': 'zurueckgezogen',
    'SIGNATURE_EN_COURS': 'laeuft', 'EN_ATTENTE_DE_SIGNATURE': 'laeuft', 'EN_ATTENTE_DE_RESULTATS': 'laeuft',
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


def run(out):
    out = pathlib.Path(out)
    meta = json.loads(get(API))
    res = sorted([r for r in meta['resources'] if r['format'] == 'csv'], key=lambda r: r['last_modified'])[-1]
    ziel = out / 'petitionen.json'
    try:
        alt = json.loads(ziel.read_text(encoding='utf-8'))
        if alt.get('quelle') == res['url'] and alt.get('version') == 2:
            print('Petitionen: Quelle unverändert')
            return
    except Exception:
        pass
    text = get(res['url']).decode('utf-8-sig')
    rows = list(csv.DictReader(io.StringIO(text)))
    regeln = themen_regeln()
    # Öffentliche Petitionen, die die Schwelle verfehlen, werden als einfache Petition neu eingetragen
    # (gleiche Nummer, zweite Zeile). Je Nummer eine Petition: Unterschriften und Datum der ersten Zeile,
    # Status aus dem Verlauf.
    gruppen = {}
    for r in rows:
        nr = zahl(r.get('PETITION_NBR'))
        if nr:
            gruppen.setdefault(nr, []).append(r)
    liste, texte = [], {}
    for nr, rs in gruppen.items():
        rs.sort(key=lambda x: datum(x.get('FILING_DATE')))
        pub = next((x for x in rs if x.get('TYPE') == 'PUB'), None)
        r = pub or rs[0]
        st = (r.get('STATUS') or '').strip()
        if len(rs) > 1 and pub and st not in ('SEUIL_ATTEINT', 'IRRECEVABLE'):
            st = 'RECLASSEE'
        for x in rs:
            for k in ('GOAL', 'MOTIVATION', 'ASSOCIATION_NAME'):
                if not (r.get(k) or '').strip() and (x.get(k) or '').strip():
                    r[k] = x[k]
        titel = sauber(r.get('OFFICIAL_TITLE'))
        t = ' ' + re.sub(r'[^a-z0-9]+', ' ', norm(titel)) + ' '
        th = [i for i, ws in regeln if any(w in t for w in ws)]
        liste.append([nr, datum(r.get('FILING_DATE')), titel, 'oeffentlich' if r.get('TYPE') == 'PUB' else 'ordentlich',
                      STATUS.get(st, st.lower()), zahl(r.get('SIGN_NBR_ELECTRONIC')), zahl(r.get('SIGN_NBR_PAPER')),
                      sauber(r.get('ASSOCIATION_NAME'))[:160], (r.get('RESIDENCY_COUNTRY') or '').strip()[:2], th])
        z, b = sauber(r.get('GOAL'))[:MAXTXT], sauber(r.get('MOTIVATION'))[:MAXTXT]
        if z or b:
            texte.setdefault(nr // 100, {})[str(nr)] = {'z': z, 'b': b}
    liste.sort(key=lambda x: (x[1], x[0]), reverse=True)
    (out / 'petitionen').mkdir(parents=True, exist_ok=True)
    for blk, d in texte.items():
        json.dump(d, open(out / 'petitionen' / f'{blk}.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    daten = [x[1] for x in liste if x[1]]
    json.dump({'version': 2, 'quelle': res['url'], 'quelle_stand': res['last_modified'][:10],
               'stand': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
               'von': min(daten) if daten else '', 'bis': max(daten) if daten else '',
               'felder': ['nr', 'datum', 'titel', 'typ', 'status', 'sig_online', 'sig_papier', 'verein', 'land', 'themen'],
               'mit_text': sorted(int(k) for d in texte.values() for k in d),
               'petitionen': liste}, open(ziel, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(len(liste), 'Petitionen (', len(rows), 'Zeilen),', sum(len(d) for d in texte.values()), 'mit Text,', len(texte), 'Textblöcke')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
