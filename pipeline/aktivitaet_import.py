"""Parlamentarische Fragen (QP) und Anwesenheit aus chd.lu Open Data (data.public.lu, CC0).

Schreibt nach <out>/:
  fragen.json      alle QP seit 2004 (Nr., Datum, Typ, Titel, Autoren, Partei, Adressaten, Antwortdatum)
  aktivitaet.json  Kennzahlen je Partei und Abgeordnetem: QP pro Jahr/Legislatur, Anwesenheit in Sitzungen,
                   Teilnahme an Abstimmungen
Aufruf: python pipeline/aktivitaet_import.py <out>   (wird auch von import_chd.py aufgerufen)
"""
import csv, io, json, re, sys, urllib.request, collections, pathlib, datetime, unicodedata

csv.field_size_limit(10**8)
ROOT = pathlib.Path(__file__).resolve().parent.parent
API = 'https://data.public.lu/api/1/datasets/{}/'
PARTY = {'csv': 'csv', 'dp': 'dp', 'lsap': 'lsap', 'adr': 'adr', 'dei greng': 'greng', 'dei lenk': 'lenk', 'piraten': 'piraten',
         'fokus': 'fokus', 'liberte - fraiheet !': 'fraiheet', 'liberte - fraiheet': 'fraiheet'}


def norm(s):
    return ' '.join(unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower().replace('"', '').split())


def pid(s):
    return PARTY.get(norm(s), '')


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'parteicheck-import'}), timeout=300) as r:
        return r.read()


def dec(b):
    try:
        return b.decode('utf-8-sig')
    except UnicodeDecodeError:
        return b.decode('latin-1')


def resources(slug):
    return json.loads(get(API.format(slug)))['resources']


def latest_csv(slug):
    r = sorted([x for x in resources(slug) if x['format'] == 'csv'], key=lambda x: x['last_modified'])[-1]
    return list(csv.DictReader(io.StringIO(dec(get(r['url']))))), {'url': r['url'], 'stand': r['last_modified']}


def run(out):
    out = pathlib.Path(out); out.mkdir(parents=True, exist_ok=True)
    meta = {}
    # ---------- Personen -> Partei (mit Jahr)
    hist = collections.defaultdict(dict)       # norm(name) -> {jahr: partei}

    def merk(name, jahr, p):
        if p:
            hist[norm(name)].setdefault(jahr, p)

    def partei(name, jahr):
        h = hist.get(norm(name))
        if not h:
            return ''
        ys = sorted(h)
        return h[max([y for y in ys if y <= jahr] or ys[:1])]

    # Abstimmungen (täglich): Teilnahme
    vr, meta['votes'] = latest_csv('liste-des-votes-en-seances-plenieres')
    abst = {}
    for r in vr:
        if r['vote_type'] == 'Not Found':
            continue
        name = f"{r['firstname']} {r['lastname']}".strip(); d = r['meeting_date'][:10]
        merk(name, d[:4], pid(r['rattachement_abrv']))
        abst[(r['meeting_date'], r['vote_name'].strip(), norm(name))] = (name, pid(r['rattachement_abrv']), r['vote_result'].strip())
    # Anwesenheit Sitzungen (Stand des Datensatzes beachten)
    pr, meta['praesenz'] = latest_csv('liste-des-presences-en-seances-publiques')
    for r in pr:
        d = datetime.datetime.strptime(r['MEETING_DATE'][:10], '%d/%m/%Y').date().isoformat()
        merk(f"{r['FIRSTNAME']} {r['NAME']}", d[:4], pid(r['POLITICAL_PARTY']))
    # Reden-Import liefert Namen -> Partei seit 2004
    pers = ROOT / 'src/site/data/reden/personen.json'
    if pers.exists():
        for n, p in json.load(open(pers, encoding='utf-8')).items():
            if norm(n) not in hist:
                hist[norm(n)]['0000'] = p
    # QP-Volltexte (2013–) enthalten die Partei der Autoren
    try:
        for r in resources('detail-des-questions-et-reponses-parlementaires-incluant-le-texte-complet'):
            if r['format'] != 'txt':
                continue
            for line in dec(get(r['url'])).splitlines():
                f = line.split('¬')
                if len(f) > 5 and re.match(r'\d{4}-\d\d-\d\d', f[2]):
                    for a in f[3].split('|'):
                        m = re.match(r'\s*(?:M\.|Mme)\s+(.+?)\s*(?:\(([^)]+)\))?\s*$', a)
                        if m and pid(f[4]):
                            merk(m.group(1), f[2][:4], pid(m.group(2) or f[4]))
    except Exception as e:  # Zusatzquelle, Import läuft auch ohne
        print('QP-Volltexte übersprungen:', e)

    # ---------- Parlamentarische Fragen
    qr, meta['fragen'] = latest_csv('liste-des-questions-parlementaires')
    TYP = {'ECRITE': 'schriftlich', 'ORALE': 'mündlich', 'URGENTE': 'dringend', 'AVEC DEBAT': 'mit Debatte'}
    fragen = []
    for r in qr:
        d = r['question_chd_entry_date'][:10]
        if d < '2004-01-01':
            continue
        autoren = [re.sub(r',\s*D[ée]put[ée]e?$', '', a).strip() for a in r['question_authors'].split(';') if a.strip() and a.strip() != 'null']
        parteien = [partei(a, d[:4]) for a in autoren]
        antw = r['response_deposit_date'][:10] if r['response_deposit_date'] not in ('', 'null') else ''
        fragen.append({'nr': r['question_number'], 'leg': r['legislature_number'], 'datum': d, 'typ': TYP.get(r['question_type'], r['question_type'].lower()),
                       'titel': ' '.join(r['question_title'].split())[:300], 'autoren': autoren, 'parteien': parteien,
                       'an': [x.split(',')[0].strip() for x in r['question_recipients'].split(';') if x.strip() and x.strip() != 'null'],
                       'antwort': antw})
    fragen.sort(key=lambda x: (x['datum'], int(x['nr']) if x['nr'].isdigit() else 0), reverse=True)
    json.dump(fragen, open(out / 'fragen.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))

    # ---------- Kennzahlen
    qp_jahr = collections.defaultdict(collections.Counter)     # partei -> jahr -> anzahl (jede Frage einmal je Partei)
    qp_person = collections.defaultdict(collections.Counter)   # person -> leg -> anzahl
    qp_leg = collections.defaultdict(collections.Counter)      # partei -> leg -> anzahl
    person_partei = {}
    for q in fragen:
        for p in set(x for x in q['parteien'] if x):
            qp_jahr[p][q['datum'][:4]] += 1
            qp_leg[p][q['leg']] += 1
        for a, p in zip(q['autoren'], q['parteien']):
            qp_person[a][q['leg']] += 1
            if p:
                person_partei[a] = p
    unbekannt = sum(1 for q in fragen if not any(q['parteien']))

    # Anwesenheit in Sitzungen je Person
    praes = collections.defaultdict(collections.Counter)
    for r in pr:
        n = f"{r['FIRSTNAME']} {r['NAME']}".strip()
        praes[n][r['MEETING_PRESENCE']] += 1
        person_partei.setdefault(n, pid(r['POLITICAL_PARTY']))
    # Teilnahme an Abstimmungen in der laufenden Legislatur (ab erster bis letzter Abstimmung der Person)
    start = '2023-11-01'
    alle = sorted({(k[0], k[1]) for k in abst if k[0] >= start})
    pers_v = collections.defaultdict(list)
    for (dt, vn, nk), (name, p, res) in abst.items():
        if dt >= start:
            pers_v[name].append((dt, res))
            person_partei.setdefault(name, p)
    teil = {}
    for name, lst in pers_v.items():
        von, bis = min(x[0] for x in lst), max(x[0] for x in lst)
        moeglich = sum(1 for a in alle if von <= a[0] <= bis)
        mit = sum(1 for x in lst if x[1] in ('Oui', 'Non', 'Abstention'))
        teil[name] = {'abgestimmt': mit, 'moeglich': moeglich}

    personen = {}
    for n in set(qp_person) | set(praes) | set(teil):
        personen[n] = {'partei': person_partei.get(n) or partei(n, '9999'), 'qp': dict(qp_person.get(n, {})),
                       'sitzungen': dict(praes.get(n, {})), 'abstimmungen': teil.get(n)}
    pr_dates = sorted(datetime.datetime.strptime(r['MEETING_DATE'][:10], '%d/%m/%Y').date().isoformat() for r in pr)
    akt = {'stand': datetime.date.today().isoformat(), 'quellen': meta,
           'praesenz_zeitraum': [pr_dates[0], pr_dates[-1]] if pr_dates else None,
           'abstimmungen_ab': start, 'abstimmungen_anzahl': len(alle),
           'qp_jahr': {p: dict(sorted(c.items())) for p, c in qp_jahr.items()}, 'qp_ohne_partei': unbekannt,
           'qp_leg': {p: dict(c) for p, c in qp_leg.items()},
           'personen': dict(sorted(personen.items()))}
    json.dump(akt, open(out / 'aktivitaet.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(len(fragen), 'Fragen,', unbekannt, 'ohne Partei,', len(personen), 'Personen')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
