"""Lädt chd.lu Open Data (data.public.lu, CC0) und schreibt kompakte JSON-Dateien nach data/chd/."""
import csv, io, json, re, sys, urllib.request, collections, pathlib, datetime, unicodedata
csv.field_size_limit(10**8)
OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'data/chd'); OUT.mkdir(parents=True, exist_ok=True)
SETS = {'votes': 'la-liste-des-votes', 'motions': 'liste-des-motions-resolutions-interpellations-et-autres',
        'lois': 'la-liste-des-projets-propositions-de-lois'}
PARTY = {'csv': 'csv', 'dp': 'dp', 'lsap': 'lsap', 'adr': 'adr', 'dei greng': 'greng', 'déi gréng': 'greng',
         'piraten': 'piraten', 'dei lenk': 'lenk', 'déi lénk': 'lenk', 'fokus': 'fokus'}
def norm(s): return unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower().strip()
def pid(s): return PARTY.get(norm(s).replace('"', ''), PARTY.get((s or '').lower().strip(), 'andere'))
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'parteicheck-import'}), timeout=120) as r: return r.read()
def latest(slug):
    d = json.loads(get(f'https://data.public.lu/api/1/datasets/{slug}/'))
    r = sorted([x for x in d['resources'] if x['format'] == 'csv'], key=lambda x: x['last_modified'])[-1]
    return r['url'], r['last_modified']
def rows(slug, plain=False):
    url, mod = latest(slug); raw = get(url)
    try: txt = raw.decode('utf-8-sig')
    except UnicodeDecodeError: txt = raw.decode('latin-1')
    rd = csv.reader(io.StringIO(txt)) if plain else csv.DictReader(io.StringIO(txt))
    out = list(rd)
    return (out[1:] if plain else out), {'url': url, 'stand': mod}
def dmy(s):
    s = (s or '').strip()
    for f in ('%d/%m/%Y', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d'):
        try: return datetime.datetime.strptime(s, f).date().isoformat()
        except ValueError: pass
    return ''
meta = {}
# --- Abstimmungen
vr, meta['votes'] = rows(SETS['votes'])
last = {}
deputy = {}  # norm(nom prenom) -> list of (date, party)
for r in vr:
    if r.get('vote_type') == 'Not Found': continue
    d = r['meeting_date'][:10]; key = (r['meeting_date'], r['vote_name'].strip())
    person = norm(r['lastname'] + ' ' + r['firstname']); p = pid(r['rattachement_abrv'])
    last[key + (person,)] = (p, r['vote_result'].strip())
    deputy.setdefault(person, {})[d[:4]] = p
VAL = {'oui': 'ja', 'non': 'nein', 'abstention': 'enthaltung'}
agg = collections.OrderedDict()
for (dt, name, person), (p, res) in sorted(last.items()):
    a = agg.setdefault((dt, name), {})
    k = VAL.get(norm(res), 'abwesend')
    a.setdefault(p, collections.Counter())[k] += 1
votes = []
for (dt, name), parts in agg.items():
    m = re.search(r'(PL|PPL|PR|PRL|PRR|PDR)?\s*(\d{4,5})', name)
    mo = re.match(r'\s*(MO|RES|R)\s*(\d+)', name, re.I)
    tot = collections.Counter(); [tot.update(c) for c in parts.values()]
    votes.append({'datum': dt[:10], 'code': name, 'dossier': m.group(2) if m else '', 'art': 'Motion' if mo else ('Gesetz' if m else 'Sonstiges'),
                  'ergebnis': 'angenommen' if tot['ja'] > tot['nein'] else 'abgelehnt',
                  'parteien': {p: {k: c[k] for k in ('ja', 'nein', 'enthaltung', 'abwesend') if c[k]} for p, c in parts.items()}})
# --- Gesetze / Projekte
lr, meta['lois'] = rows(SETS['lois'])
lois = {}
for r in lr:
    dep = dmy(r['LAW_DEPOSIT_DATE'])
    if dep < '2004-01-01': continue
    lois[r['LAW_NUMBER'].strip()] = {'nr': r['LAW_NUMBER'].strip(), 'typ': r['LAW_TYPE'], 'depot': dep, 'erledigt': dmy(r['LAW_EVACUATION_DATE']),
        'status': r['LAW_STATUS'], 'titel': ' '.join(r['LAW_TITLE'].split())[:400], 'autoren': ' '.join(r['LAW_AUTHORS'].split())[:200]}
# --- Motionen
mr, meta['motions'] = rows(SETS['motions'], plain=True)
def author_party(a, year):
    n = norm(re.sub(r'^(Monsieur|Madame)\s+', '', a or ''))
    hist = deputy.get(n)
    if not hist:  # Format "Nom Prenom" vs "Prenom Nom"
        parts = n.split(); hist = deputy.get(' '.join(parts[1:] + parts[:1])) if len(parts) > 1 else None
    if not hist:
        g = norm(a); return next((v for k, v in PARTY.items() if k in g), '')
    ys = sorted(hist); y = max([x for x in ys if x <= year] or ys[:1]); return hist[y]
motions = []; motions_alt = []   # vor 2004: nur fürs Abgeordneten-Archiv (motionen_archiv.json)
for r in mr:
    if len(r) < 9: continue
    # Spalten: TYPE, SUBTYPE, TYPE, SUBTYPE, STATUS, DEPOSIT_DATE, EVACUATION_DATE, TITLE, AUTHORS, LINK
    dep = dmy(r[5])
    if dep < '1994-01-01': continue
    (motions if dep >= '2004-01-01' else motions_alt).append({'typ': r[2], 'untertyp': r[3], 'status': r[4].replace('ETAT_', '').replace('_', ' ').lower(), 'depot': dep,
        'titel': ' '.join(r[7].split())[:400], 'autoren': r[8].strip(), 'partei': author_party(r[8], dep[:4]), 'dossier': (r[9] if len(r) > 9 else '').strip()})
for v in votes:
    l = lois.get(v['dossier']); v['titel'] = l['titel'] if l else ''
# --- Abstimmungen nach dem letzten 109-Tag aus den Comptes rendus (109 endet am 15.07.2026, siehe cro_stimmen.py)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
try:
    import cro_stimmen
    bis109 = max((v['datum'] for v in votes), default='')
    if bis109:
        ab = (datetime.date.fromisoformat(bis109) + datetime.timedelta(days=1)).isoformat()
        cro = cro_stimmen.run(OUT, ab)
        for v in cro:
            l = lois.get(v['dossier'])
            if l and not v['titel']:
                v['titel'] = l['titel']
        votes += cro
        meta['votes_cro'] = {'von': ab, 'bis': max((v['datum'] for v in cro), default=''), 'anzahl': len(cro),
                             'quelle': 'https://www.chd.lu/fr/chamberblietchen'}
        print(len(cro), 'Abstimmungen aus Comptes rendus ab', ab)
except Exception as e:
    print('CRO-Abstimmungen fehlgeschlagen:', repr(e))
json.dump(votes, open(OUT / 'abstimmungen.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(sorted(lois.values(), key=lambda x: x['depot'], reverse=True), open(OUT / 'gesetze.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(sorted(motions, key=lambda x: x['depot'], reverse=True), open(OUT / 'motionen.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(sorted(motions_alt, key=lambda x: x['depot'], reverse=True), open(OUT / 'motionen_archiv.json', 'w'), ensure_ascii=False, separators=(',', ':'))
meta['importiert'] = datetime.datetime.utcnow().isoformat(timespec='seconds') + 'Z'
json.dump(meta, open(OUT / 'meta.json', 'w'), ensure_ascii=False, indent=1)
print(len(votes), 'Abstimmungen,', len(lois), 'Gesetze,', len(motions), 'Motionen')
# --- Parlamentarische Fragen und Anwesenheit (eigene Datei, Fehler dort stoppen den Import nicht)
try:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import aktivitaet_import
    aktivitaet_import.run(OUT)
except Exception as e:
    print('Aktivität/QP-Import fehlgeschlagen:', repr(e))
# --- Volltexte schriftlicher Fragen und Antworten (2013–heute), nur bei neuer Quelldatei
try:
    import qp_texte
    qp_texte.run(OUT)
except Exception as e:
    print('QP-Volltexte fehlgeschlagen:', repr(e))
# --- Gleiche Fragen erneut gestellt (doppelte-fragen.html): Abgleich aller Volltexte ab 2018
try:
    import doppelte_fragen
    doppelte_fragen.run(OUT)
except Exception as e:
    print('Doppelte Fragen fehlgeschlagen:', repr(e))
# --- Petitionen seit 2006 (eigene Übersichtsseite), nur bei neuer Quelldatei
try:
    import petitionen_import
    petitionen_import.run(OUT)
except Exception as e:
    print('Petitionen fehlgeschlagen:', repr(e))
# --- Stand der Dossiers ab 12/2018 (Etat des travaux), vor den Profilen (Berichterstatter), nur bei neuer Quelldatei
try:
    import etat_travaux
    etat_travaux.run(OUT)
except Exception as e:
    print('Etat des travaux fehlgeschlagen:', repr(e))
# --- Zusammensetzung der Kommissionen, Delegationen und Organe (Seite kommissionen.html)
try:
    import kommissionen_import
    kommissionen_import.run(OUT)
except Exception as e:
    print('Kommissionen fehlgeschlagen:', repr(e))
# --- Profile aller Abgeordneten (nach QP/Motionen, weil es deren Dateien liest; Fehler stoppen den Import nicht)
try:
    import abgeordnete_import
    abgeordnete_import.run(OUT)
except Exception as e:
    print('Abgeordnetenprofile fehlgeschlagen:', repr(e))
