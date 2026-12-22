#!/usr/bin/env python3
"""Öffentlicher Transport für parteicheck.lu (transport.html). Läuft in GitHub Actions (transport.yml).

1. Staatsgelder je Empfänger: Budget-Dateien des Finanzministeriums auf data.public.lu (budget-JJJJ, CC0).
   Jeder Artikel des Ministeriums wird über seinen Wortlaut einem Empfänger zugeordnet (CFL, Luxtram, AVL,
   TICE, private RGTR-Betreiber, Schülertransport, Spezialtransport/Adapto, Gemeinden …). Ausgeführte Zahlen
   („Compte provisoire“) haben Vorrang vor dem gestimmten Budget und dem Entwurf.
   -> src/site/data/transport/geld.json
2. Linien: Fahrplan GTFS der Administration des transports publics (data.public.lu, CC0). Fahrten je Tag,
   erste/letzte Abfahrt und Takt je Linie an einem typischen Schultag, Samstag und Sonntag.
   -> src/site/data/transport/linien.json
3. RGTR nach Betreibern: von Hand gepflegt aus Ministerantworten (src/data/transport/rgtr_betreiber.json),
   wird nur durchgereicht. -> src/site/data/transport/rgtr.json

  python pipeline/transport_import.py [--nur geld|linien|rgtr]
"""
import argparse, collections, csv, datetime, io, json, pathlib, re, sys, urllib.request, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'src/site/data/transport'
UA = {'User-Agent': 'parteicheck-transport-import/1.0'}
API = 'https://data.public.lu/api/1/datasets/{}/'
GTFS_SLUG = 'horaires-et-arrets-des-transport-publics-gtfs'


def get(url, timeout=300):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:  # noqa
        return r.read()


def dataset(slug):
    return json.loads(get(API.format(slug)))


# ---------------------------------------------------------------- 1. Geld
# Reihenfolge zählt: erster Treffer gewinnt. (id, Muster auf den Libellé, Ausschluss-Muster)
EMPF = [
    ('luxtram_inv', r"(investissement.*tram|tramway.*investissement|capital de Luxtram|remisage et de maintenance)", None),
    ('luxtram', r"Luxtram", None),
    ('fonds_rail', r"fonds du rail", None),
    ('rail_int', r"raccordements ferroviaires internationaux|infrastructures ferroviaires internationa", None),
    ('cfl_pension', r"pensions du personnel", r"Fonds de pension"),
    ('cfl', r"S\.\s?N\.\s?des\s?C\.?\s?F\.?\s?L", r"détachés|Fonds de pension"),
    ('avl', r"Ville de Luxembourg.*convention|autobus.*Ville de Luxembourg", None),
    ('tice', r"T\.I\.C\.E", None),
    ('schule', r"transports? scolaires? assurés|autobus.*établissements scolaires|ATSEE|transport des élèves de l'enseignement postprimaire", None),
    # Adapto: Transport auf Bestellung (occasionnel / à la demande / sur commande); Mobibus: regelmäßiger Spezialtransport
    ('adapto', r"(occasionnels|à la demande|sur commande).*(spécifiques|infirmes)|(spécifiques|infirmes).*(occasionnels|à la demande|sur commande)", r"Cours de formation"),
    ('mobibus', r"transports? spécifiques|Transports effectués pour le compte des élèves.*éducation différenciée", r"Cours de formation"),
    ('grenz', r"transfrontaliers", None),
    ('gemeinden', r"Late Night Bus|terminus d'une ligne RGTR", None),
    ('rgtr', r"autobus.*entreprises privées|entreprises privées.*autobus", r"établissements scolaires"),
]
EMPF_RE = [(k, re.compile(p, re.I), re.compile(x, re.I) if x else None) for k, p, x in EMPF]


def empfaenger(libelle):
    for k, p, x in EMPF_RE:
        if p.search(libelle) and not (x and x.search(libelle)):
            return k
    return None


def budget_dateien():
    """Ausgaben-XLSX je Budgetjahr (nur download.data.public.lu)."""
    out = {}
    seite = 1
    while True:
        d = json.loads(get(f'https://data.public.lu/api/1/datasets/?q=budget&organization=&page_size=100&page={seite}'))
        for x in d['data']:
            m = re.fullmatch(r'budget-(\d{4})', x['slug'])
            if not m:
                continue
            j = int(m.group(1))
            for r in x['resources']:
                u, t = r['url'], (r['title'] or '').lower()
                if r['format'] != 'xlsx' or 'download.data.public.lu' not in u or 'recette' in (t + u.lower()):
                    continue
                out.setdefault(j, []).append(u)
        if not d.get('next_page'):
            break
        seite += 1
    return out


def spalten(kopf, jahr):
    """Kopfzeile -> {spaltenindex: (art, jahr)}"""
    sp = {}
    for i, h in enumerate(kopf):
        h = str(h or '').strip()
        if m := re.fullmatch(r'Compte provisoire (\d{4})', h):
            sp[i] = ('ist', int(m.group(1)))
        elif m := re.fullmatch(r'Budget vot[ée] (\d{4})', h):
            sp[i] = ('vote', int(m.group(1)))
        elif re.fullmatch(r'\d{4}(\.0)?', h) and int(float(h)) == jahr:
            sp[i] = ('projet', jahr)
    return sp


def geld():
    import openpyxl
    # (jahr, art) -> (budgetdatei-jahr, [(empf, nr, text, wert)]); je (jahr, art) zählt nur eine Datei (die jüngste)
    zeilen = {}
    quellen = []
    for jahr, urls in sorted(budget_dateien().items()):
        for u in urls:
            wb = openpyxl.load_workbook(io.BytesIO(get(u)), read_only=True, data_only=True)
            for ws in wb:
                if 'recette' in ws.title.lower():
                    continue
                rows = ws.iter_rows(values_only=True)
                kopf = next(rows, None)
                if not kopf or 'Libellé' not in [str(h or '').strip() for h in kopf]:
                    continue
                sp = spalten(kopf, jahr)
                neu = {k: [] for k in sp.values()}
                for r in rows:
                    if r[0] != 'Article' or not r[4]:
                        continue
                    lib = ' '.join(str(r[4]).split())
                    e = empfaenger(lib)
                    if not e:
                        continue
                    for i, k in sp.items():
                        if isinstance(r[i], (int, float)) and r[i]:
                            neu[k].append((e, str(r[3]), lib, round(r[i])))
                benutzt = False
                for (art, j), z in neu.items():
                    if z and (zeilen.get((j, art), (0,))[0] <= jahr):
                        zeilen[(j, art)] = (jahr, z)
                        benutzt = True
                if benutzt:
                    quellen.append({'budget': jahr, 'url': u, 'blatt': ws.title})
    jahre = {}
    for j in sorted({j for j, _ in zeilen}):
        art = next(a for a in ('ist', 'vote', 'projet') if (j, a) in zeilen)
        datei, z = zeilen[(j, art)]
        jj = jahre.setdefault(str(j), {'art': art, 'budget': datei, 'empf': {}})
        for e, nr, lib, v in z:
            x = jj['empf'].setdefault(e, {'wert': 0, 'artikel': []})
            x['wert'] += v
            x['artikel'].append({'nr': nr, 'text': lib, 'wert': v})
        for x in jj['empf'].values():
            x['artikel'].sort(key=lambda a: -a['wert'])
    return {'stand': datetime.date.today().isoformat(), 'jahre': dict(sorted(jahre.items())), 'quellen': quellen,
            'lizenz': 'CC0, Ministère des Finances via data.public.lu'}


# ---------------------------------------------------------------- 2. Linien
NETZ = {'1': 'rgtr', '6': 'avl', '16': 'tice', '111': 'tram', '11': 'zug', '171': 'cflbus'}


def sek(t):
    h, m, s = t.split(':')
    return int(h) * 3600 + int(m) * 60 + int(s)


def linien():
    d = dataset(GTFS_SLUG)
    res = sorted([r for r in d['resources'] if r['format'] == 'zip' or r['url'].endswith('.zip')], key=lambda r: r['last_modified'])[-1]
    z = zipfile.ZipFile(io.BytesIO(get(res['url'])))
    rd = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), encoding='utf-8-sig'))
    routes = {r['route_id']: r for r in rd('routes.txt')}
    # aktive Dienste je Datum
    aktiv = collections.defaultdict(set)
    for c in rd('calendar.txt'):
        a = datetime.datetime.strptime(c['start_date'], '%Y%m%d').date()
        b = datetime.datetime.strptime(c['end_date'], '%Y%m%d').date()
        tage = [c[w] == '1' for w in ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')]
        x = a
        while x <= b:
            if tage[x.weekday()]:
                aktiv[x].add(c['service_id'])
            x += datetime.timedelta(days=1)
    for c in rd('calendar_dates.txt'):
        x = datetime.datetime.strptime(c['date'], '%Y%m%d').date()
        (aktiv[x].add if c['exception_type'] == '1' else aktiv[x].discard)(c['service_id'])
    trips = {}
    dienst_fahrten = collections.Counter()
    for t in rd('trips.txt'):
        trips[t['trip_id']] = t
        dienst_fahrten[t['service_id']] += 1
    # Referenztage: der häufigste Dienstplan unter allen Dienstagen/Samstagen/Sonntagen des Fahrplans
    # (normaler Schultag statt Feiertag, Vorabend eines Feiertags oder Ferien)
    def bester(wd):
        tage = sorted(x for x in aktiv if x.weekday() == wd and aktiv[x])
        plan = collections.Counter(frozenset(aktiv[x]) for x in tage)
        oft = max(plan.values())
        kand = [x for x in tage if plan[frozenset(aktiv[x])] == oft]
        return max(kand, key=lambda x: (sum(dienst_fahrten[s] for s in aktiv[x]), -x.toordinal()))
    ref = {'werktag': bester(1), 'samstag': bester(5), 'sonntag': bester(6)}
    # Abfahrt am ersten Halt, Fahrtdauer, Halte
    start, ende, halte = {}, {}, collections.Counter()
    for s in rd('stop_times.txt'):
        tid = s['trip_id']
        t = sek(s['departure_time'] or s['arrival_time'])
        halte[tid] += 1
        if tid not in start or t < start[tid][0]:
            start[tid] = (t, s['stop_id'])
        if tid not in ende or t > ende[tid][0]:
            ende[tid] = (t, s['stop_id'])
    stops = {s['stop_id']: s['stop_name'] for s in rd('stops.txt')}
    out = {}
    for tid, t in trips.items():
        if tid not in start:
            continue
        r = routes[t['route_id']]
        key = (r['agency_id'], r['route_short_name'])
        L = out.setdefault(key, {'netz': NETZ.get(r['agency_id'], r['agency_id']), 'linie': r['route_short_name'],
                                 'name': r['route_long_name'], 'tage': {k: [] for k in ref}, 'enden': collections.Counter(),
                                 'dauer': [], 'halte': []})
        for k, x in ref.items():
            if t['service_id'] in aktiv[x]:
                L['tage'][k].append((start[tid][0], t['direction_id']))
        L['enden'][(stops.get(start[tid][1], ''), stops.get(ende[tid][1], ''))] += 1
        L['dauer'].append(ende[tid][0] - start[tid][0])
        L['halte'].append(halte[tid])

    def hhmm(s):
        return f'{s // 3600 % 24:02d}:{s % 3600 // 60:02d}'

    def takt(abf, von, bis):
        """mittlerer Abstand in Minuten in der stärkeren Richtung zwischen von und bis Uhr"""
        best = None
        for d in {r for _, r in abf}:
            n = sum(1 for t, r in abf if r == d and von * 3600 <= t < bis * 3600)
            best = max(best or 0, n)
        return round((bis - von) * 60 / best) if best and best >= 2 else None

    liste = []
    for L in out.values():
        e = {'netz': L['netz'], 'linie': L['linie']}
        (a, b), _ = L['enden'].most_common(1)[0]
        e['von'], e['bis'] = a, b
        if L['name']:
            e['name'] = L['name']
        e['halte'] = round(sorted(L['halte'])[len(L['halte']) // 2])
        e['min'] = round(sorted(L['dauer'])[len(L['dauer']) // 2] / 60)
        for k, abf in L['tage'].items():
            abf.sort()
            e[k] = {'fahrten': len(abf)}
            if abf:
                e[k].update({'erste': hhmm(abf[0][0]), 'letzte': hhmm(abf[-1][0]),
                             'takt_spitze': takt(abf, 7, 9), 'takt_tag': takt(abf, 9, 16), 'takt_abend': takt(abf, 20, 23)})
        liste.append(e)
    liste.sort(key=lambda e: (e['netz'], [int(x) if x.isdigit() else x for x in re.split(r'(\d+)', e['linie'])]))
    return {'stand': datetime.date.today().isoformat(), 'fahrplan': res['title'], 'quelle': res['url'],
            'referenztage': {k: v.isoformat() for k, v in ref.items()},
            'lizenz': 'CC0, Administration des transports publics via data.public.lu', 'linien': liste}


# ---------------------------------------------------------------- main
def schreibe(name, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / name
    neu = json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
    alt = p.read_text(encoding='utf-8') if p.exists() else ''
    strip = lambda s: re.sub(r'"stand":"[^"]*"', '', s)
    if strip(alt) != strip(neu):
        p.write_text(neu, encoding='utf-8')
        print('geschrieben', p, len(neu))
    else:
        print('unverändert', p)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--nur', choices=['geld', 'linien', 'rgtr'])
    a = ap.parse_args()
    if a.nur in (None, 'geld'):
        schreibe('geld.json', geld())
    if a.nur in (None, 'linien'):
        schreibe('linien.json', linien())
    if a.nur in (None, 'rgtr'):
        src = ROOT / 'src/data/transport/rgtr_betreiber.json'
        if src.exists():
            schreibe('rgtr.json', json.loads(src.read_text(encoding='utf-8')))
