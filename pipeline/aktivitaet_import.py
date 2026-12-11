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
    fragen = []; fragen_alt = []   # vor 2004: nur fürs Abgeordneten-Archiv (fragen_archiv.json)
    for r in qr:
        d = r['question_chd_entry_date'][:10]
        if d < '1994-01-01':
            continue
        autoren = [re.sub(r',\s*D[ée]put[ée]e?$', '', a).strip() for a in r['question_authors'].split(';') if a.strip() and a.strip() != 'null']
        parteien = [partei(a, d[:4]) for a in autoren]
        antw = r['response_deposit_date'][:10] if r['response_deposit_date'] not in ('', 'null') else ''
        (fragen if d >= '2004-01-01' else fragen_alt).append({'nr': r['question_number'], 'leg': r['legislature_number'], 'datum': d, 'typ': TYP.get(r['question_type'], r['question_type'].lower()),
                       'titel': ' '.join(r['question_title'].split())[:300], 'autoren': autoren, 'parteien': parteien,
                       'an': [x.split(',')[0].strip() for x in r['question_recipients'].split(';') if x.strip() and x.strip() != 'null'],
                       'antwort': antw})
    fragen.sort(key=lambda x: (x['datum'], int(x['nr']) if x['nr'].isdigit() else 0), reverse=True)

    # ---------- Kennzahlen, alles je Legislatur (Stichtag: Wahltag)
    WAHL = [('2004-2009', '2004-06-13'), ('2009-2013', '2009-06-07'), ('2013-2018', '2013-10-20'),
            ('2018-2023', '2018-10-14'), ('2023-2028', '2023-10-08')]

    def leg_of(d):
        cur = None
        for lid, start in WAHL:
            if d >= start:
                cur = lid
        return cur

    for q in fragen:
        q['legislatur'] = leg_of(q['datum'])
    json.dump(fragen, open(out / 'fragen.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    json.dump(sorted(fragen_alt, key=lambda x: x['datum'], reverse=True), open(out / 'fragen_archiv.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    qp_jahr = collections.defaultdict(collections.Counter)     # partei -> jahr -> anzahl (jede Frage einmal je Partei)
    qp_leg = collections.defaultdict(collections.Counter)      # partei -> legislatur -> anzahl
    P = collections.defaultdict(lambda: collections.defaultdict(lambda: {'partei': collections.Counter(), 'qp': 0,
                                                                        'sitzungen': collections.Counter(), 'abstimmungen': None}))
    for q in fragen:
        lg = q['legislatur']
        for p in set(x for x in q['parteien'] if x):
            qp_jahr[p][q['datum'][:4]] += 1
            if lg:
                qp_leg[p][lg] += 1
        if not lg:
            continue
        for a, p in zip(q['autoren'], q['parteien']):
            P[lg][a]['qp'] += 1
            if p:
                P[lg][a]['partei'][p] += 1
    unbekannt = sum(1 for q in fragen if not any(q['parteien']))

    # Anwesenheit in Sitzungen
    pr_dates = []
    for r in pr:
        d = datetime.datetime.strptime(r['MEETING_DATE'][:10], '%d/%m/%Y').date().isoformat(); pr_dates.append(d)
        lg = leg_of(d); n = f"{r['FIRSTNAME']} {r['NAME']}".strip()
        P[lg][n]['sitzungen'][r['MEETING_PRESENCE']] += 1
        if pid(r['POLITICAL_PARTY']):
            P[lg][n]['partei'][pid(r['POLITICAL_PARTY'])] += 1
    pr_dates.sort()
    praes_zeit = collections.defaultdict(list)
    for d in pr_dates:
        praes_zeit[leg_of(d)].append(d)

    # Teilnahme an Abstimmungen je Legislatur (zwischen erster und letzter Abstimmung der Person)
    votes_leg = collections.defaultdict(set)
    pers_v = collections.defaultdict(lambda: collections.defaultdict(list))
    for (dt, vn, nk), (name, p, res) in abst.items():
        lg = leg_of(dt[:10]); votes_leg[lg].add((dt, vn))
        pers_v[lg][name].append((dt, res))
        if p:
            P[lg][name]['partei'][p] += 1
    for lg, pv in pers_v.items():
        alle = sorted(votes_leg[lg])
        for name, lst in pv.items():
            von, bis = min(x[0] for x in lst), max(x[0] for x in lst)
            P[lg][name]['abstimmungen'] = {'abgestimmt': sum(1 for x in lst if x[1] in ('Oui', 'Non', 'Abstention')),
                                           'moeglich': sum(1 for a in alle if von <= a[0] <= bis)}
    legislaturen = {}
    for lg, pers in P.items():
        if not lg:
            continue
        out_p = {}
        for n, x in pers.items():
            pt = x['partei'].most_common(1)[0][0] if x['partei'] else partei(n, lg[:4])
            out_p[n] = {'partei': pt, 'qp': x['qp'], 'sitzungen': dict(x['sitzungen']), 'abstimmungen': x['abstimmungen']}
        vl = sorted(votes_leg.get(lg, []))
        pz = praes_zeit.get(lg, [])
        legislaturen[lg] = {'praesenz_zeitraum': [pz[0], pz[-1]] if pz else None,
                            'abstimmungen_zeitraum': [vl[0][0][:10], vl[-1][0][:10]] if vl else None,
                            'abstimmungen_anzahl': len(vl), 'personen': dict(sorted(out_p.items()))}
    akt = {'stand': datetime.date.today().isoformat(), 'quellen': meta,
           'qp_jahr': {p: dict(sorted(c.items())) for p, c in qp_jahr.items()}, 'qp_ohne_partei': unbekannt,
           'qp_leg': {p: dict(c) for p, c in qp_leg.items()},
           'legislaturen': dict(sorted(legislaturen.items(), reverse=True))}
    json.dump(akt, open(out / 'aktivitaet.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(len(fragen), 'Fragen,', unbekannt, 'ohne Partei,', {k: len(v['personen']) for k, v in legislaturen.items()}, 'Personen je Legislatur')

if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
