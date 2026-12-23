#!/usr/bin/env python3
"""Pünktlichkeit im öffentlichen Transport (transport.html#puenktlichkeit). Läuft alle 15 Minuten in GitHub Actions
(main: .github/workflows/puenktlichkeit.yml).

Quelle: Abfahrts-API von mobiliteit.lu (Administration des transports publics, HAFAS, CC BY 4.0).
Schlüssel nur aus der Umgebungsvariable MOBILITEIT_API_KEY (GitHub-Secret); er wird nie geschrieben oder ausgegeben.

Ablauf je Lauf:
  1. Abfahrten der nächsten FENSTER Minuten an den Knoten (KNOTEN) abfragen.
  2. Je Fahrt und Halt die jüngste Beobachtung im Zustand <zustand>/<JJJJ-MM-TT>.json festhalten
     (Prognose kurz vor Abfahrt, Ausfall). Der Zustand liegt im Actions-Cache, nicht im Repo.
  3. Abgeschlossene Tage, die in puenktlichkeit.json fehlen, je Linie zusammenfassen.

  python pipeline/puenktlichkeit.py --zustand zustand [--probe]
"""
import argparse, collections, datetime, json, os, pathlib, re, sys, time, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'src/site/data/transport/puenktlichkeit.json'
API = 'https://cdt.hafas.de/opendata/apiserver/'
TZ = ZoneInfo('Europe/Luxembourg')
UA = {'User-Agent': 'parteicheck-puenktlichkeit/1.0'}
TAGE = 120      # Tage in der Auswertung
FENSTER = 20    # Minuten voraus je Abfrage (Läufe alle 15 Minuten, etwas Überlappung)
FELDER = ['fahrten', 'mit_echtzeit', 'summe_min', 'ab_3_min', 'ab_5_min', 'ab_10_min', 'ausfaelle']

# Knoten: Bahnhöfe und Busknoten im ganzen Land (Suchbegriff für location.name)
KNOTEN = [
    'Luxembourg, Gare Centrale', 'Luxembourg, Hamilius', 'Kirchberg, Luxexpo', 'Pfaffenthal-Kirchberg, Gare',
    'Howald, Gare', 'Gasperich, Ban de Gasperich', 'Esch-sur-Alzette, Gare', 'Belval-Université, Gare',
    'Differdange, Gare', 'Dudelange-Ville, Gare', 'Bettembourg, Gare', 'Pétange, Gare', 'Mersch, Gare',
    'Ettelbruck, Gare', 'Diekirch, Gare', 'Wiltz, Gare', 'Clervaux, Gare', 'Troisvierges, Gare',
    'Echternach, Gare routière', 'Grevenmacher, Gare routière', 'Remich, Gare routière',
    'Mondorf-les-Bains, Gare routière', 'Junglinster, Gare routière', 'Redange, Post', 'Mamer, Gare',
    'Strassen, Centre', 'Bertrange, Belle Etoile', 'Wasserbillig, Gare', 'Steinfort, Gare routière', 'Vianden, Gare routière',
]


def get_json(endpoint, **params):
    key = os.environ.get('MOBILITEIT_API_KEY', '').strip()
    if not key:
        sys.exit('MOBILITEIT_API_KEY fehlt')
    q = urllib.parse.urlencode({'accessId': key, 'format': 'json', **params})
    fehler = ''
    for versuch in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(API + endpoint + '?' + q, headers=UA), timeout=45) as r:
                return json.loads(r.read())
        except Exception as e:  # nur Typ und Code ausgeben: die URL enthält den Schlüssel
            fehler = f'{type(e).__name__} {getattr(e, "code", "")}'.strip()
            time.sleep(4 * (versuch + 1))
    raise RuntimeError(f'{endpoint}: {fehler}')


def liste(x):
    return x if isinstance(x, list) else [x] if x else []


def knoten_ids(zustand):
    """Suchbegriff -> HAFAS-Halt (einmal aufgelöst, im Zustand gemerkt)."""
    p = zustand / 'knoten.json'
    ids = json.loads(p.read_text()) if p.exists() else {}
    for name in KNOTEN:
        if name in ids:
            continue
        try:
            d = get_json('location.name', input=name, type='S', maxNo=1)
        except RuntimeError as e:
            print('Halt nicht auflösbar:', name, e)
            continue
        for x in liste(d.get('stopLocationOrCoordLocation')):
            x = x.get('StopLocation') or x
            if isinstance(x, dict) and (x.get('extId') or x.get('id')):
                ids[name] = {'id': x.get('extId') or x.get('id'), 'name': x.get('name')}
                print('Halt', name, '->', x.get('name'))
                break
    p.write_text(json.dumps(ids, ensure_ascii=False, indent=1))
    return ids


def zeit(d, t):
    return datetime.datetime.fromisoformat(f'{d}T{t}').replace(tzinfo=TZ) if d and t else None


def linie(prod, dep):
    """(Netz, Linie): Busse und Tram nach Liniennummer, Züge nach Gattung (RB, RE, IC, TER …)."""
    kat = str(prod.get('catOutL') or prod.get('catOut') or '').strip()
    nr = str(prod.get('line') or prod.get('displayNumber') or prod.get('num') or '').strip()
    nr = re.sub(r'^(bus|tram)\s+', '', nr or str(dep.get('name') or ''), flags=re.I).strip()
    k = kat.lower()
    if 'tram' in k:
        return 'tram', nr or 'T1'
    if 'bus' in k or not kat:
        return 'bus', nr
    return 'zug', str(prod.get('catOut') or kat).strip()


def messen(zustand, probe=False):
    zustand.mkdir(parents=True, exist_ok=True)
    tage = {}
    erfasst = 0
    for name, k in knoten_ids(zustand).items():
        try:
            d = get_json('departureBoard', id=k['id'], duration=FENSTER)
        except RuntimeError as e:
            print('Abfahrten fehlen:', name, e)
            continue
        deps = liste(d.get('Departure'))
        if probe and deps:
            print('Beispiel', name, json.dumps(deps[0], ensure_ascii=False)[:2000])
            probe = False
        for dep in deps:
            prod = (liste(dep.get('Product')) or [{}])[0]
            soll = zeit(dep.get('date'), dep.get('time'))
            if not soll:
                continue
            ist = zeit(dep.get('rtDate') or dep.get('date'), dep.get('rtTime'))
            ref = (dep.get('JourneyDetailRef') or {}).get('ref') or f"{dep.get('name')}|{dep.get('direction')}|{soll:%H%M}"
            tag = soll.date().isoformat()
            if tag not in tage:
                p = zustand / f'{tag}.json'
                tage[tag] = json.loads(p.read_text()) if p.exists() else {}
            netz, lin = linie(prod, dep)
            v = None if ist is None else round((ist - soll).total_seconds() / 60, 1)
            tage[tag][f"{k['id']}|{ref}"] = [netz, lin, v, 1 if dep.get('cancelled') else 0,
                                             str(prod.get('operator') or '')[:80]]
            erfasst += 1
    for tag, eintr in tage.items():
        (zustand / f'{tag}.json').write_text(json.dumps(eintr, ensure_ascii=False, separators=(',', ':')))
    grenze = (datetime.datetime.now(TZ).date() - datetime.timedelta(days=3)).isoformat()
    for p in zustand.glob('20*.json'):
        if p.stem < grenze:
            p.unlink()
    print(erfasst, 'Abfahrten erfasst')


def auswerten(zustand):
    out = json.loads(OUT.read_text()) if OUT.exists() else {}
    tage = out.get('tage', {})
    betr = out.get('betreiber', {})
    heute = datetime.datetime.now(TZ).date().isoformat()
    neu = []
    for p in sorted(zustand.glob('20*.json')):
        if p.stem >= heute or p.stem in tage:
            continue
        st = {}
        ops = collections.defaultdict(collections.Counter)
        for netz, lin, v, x, op in json.loads(p.read_text()).values():
            key = f'{netz}:{lin}'
            s = st.setdefault(key, [0] * len(FELDER))
            s[0] += 1
            if x:
                s[6] += 1
            elif v is not None:
                v = max(v, 0)
                s[1] += 1; s[2] += v; s[3] += v >= 3; s[4] += v >= 5; s[5] += v >= 10
            if op:
                ops[key][op] += 1
        tage[p.stem] = {k: [round(a, 1) if isinstance(a, float) else a for a in s] for k, s in st.items()}
        for k, c in ops.items():
            betr[k] = c.most_common(1)[0][0]
        neu.append(p.stem)
    if not neu:
        print('keine neuen Tage')
        return False
    tage = dict(sorted(tage.items())[-TAGE:])
    knoten = zustand / 'knoten.json'
    out = {'stand': max(tage), 'felder': FELDER, 'tage': tage, 'betreiber': dict(sorted(betr.items())),
           'knoten': sorted(k['name'] for k in json.loads(knoten.read_text()).values()) if knoten.exists() else [],
           'fenster_min': FENSTER,
           'quelle': 'mobiliteit.lu OpenData-API (Administration des transports publics), CC BY 4.0'}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print('ausgewertet:', ', '.join(neu))
    return True


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--zustand', required=True, type=pathlib.Path)
    ap.add_argument('--probe', action='store_true', help='erste Abfahrt vollständig ausgeben (Feldnamen prüfen)')
    ap.add_argument('--nur-auswerten', action='store_true')
    a = ap.parse_args()
    if not a.nur_auswerten:
        messen(a.zustand, a.probe)
    auswerten(a.zustand)
