"""Einwohner je Gemeinde: python3 pipeline/einwohner_import.py [ausgabe.json]
Wird von statec_import.py (Workflow statistik.yml, monatlich) mit aufgerufen.

Quellen (beide CC0 bzw. Wiederverwendung mit Quellenangabe):
  - RNPP (Registre national des personnes physiques, CTIE) auf data.public.lu, vierteljährlich:
    Einwohner je Gemeinde nach Geschlecht und minderjährig/volljährig. Alle CSV-Stände seit 2024.
  - STATEC/LUSTAT DF_X021 (Bevölkerung am 1. Januar je Gemeinde, ab 2004, auf heutigem Gebietsstand)
    und DF_X020 (Einwohner je km², daraus die Fläche).
Fällt eine Quelle aus, bleiben ihre Werte aus der bisherigen Datei stehen.
Kanton aus dem STATEC-Code (erste zwei Ziffern), daraus Wahlbezirk (Chamber) und Distrikt (bis 2015).
Piraten-Sitze (Wahl 2023) aus src/site/data/gemeinden/wahlen2023.json und status.json.
"""
import csv, io, json, pathlib, sys, time, unicodedata, urllib.request, re

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'src/site/data/statec/einwohner.json'
UA = {'User-Agent': 'parteicheck.lu Datenimport (Open Data)'}
RNPP_DS = 'registre-national-des-personnes-physiques-rnpp-population-par-commune-population-per-municipality'
RNPP_API = f'https://data.public.lu/api/1/datasets/{RNPP_DS}/'
RNPP_WEB = f'https://data.public.lu/fr/datasets/{RNPP_DS}/'
LUSTAT = 'https://lustat.statec.lu/rest/data/LU1,{flow},1.1/all?startPeriod=2004&dimensionAtObservation=AllDimensions&format=jsondata'
LUSTAT_WEB = 'https://lustat.statec.lu/vis?df[ds]=ds-release&df[ag]=LU1&df[id]=DF_X021'

KANTONE = {'01': 'Capellen', '02': 'Esch-sur-Alzette', '03': 'Luxembourg', '04': 'Mersch', '05': 'Clervaux', '06': 'Diekirch',
           '07': 'Redange', '08': 'Wiltz', '09': 'Vianden', '10': 'Echternach', '11': 'Grevenmacher', '12': 'Remich'}
# Wahlbezirke der Chamber (Loi électorale, Art. 128) und Distrikte (bis zur Abschaffung 2015)
WAHLBEZIRK = {'01': 'sud', '02': 'sud', '03': 'zentrum', '04': 'zentrum', '05': 'nord', '06': 'nord', '07': 'nord', '08': 'nord',
              '09': 'nord', '10': 'ost', '11': 'ost', '12': 'ost'}
DISTRIKT = {'01': 'luxembourg', '02': 'luxembourg', '03': 'luxembourg', '04': 'luxembourg', '05': 'diekirch', '06': 'diekirch',
            '07': 'diekirch', '08': 'diekirch', '09': 'diekirch', '10': 'grevenmacher', '11': 'grevenmacher', '12': 'grevenmacher'}


def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.read()
        except Exception as e:
            if i == tries - 1:
                raise
            print('  erneut:', url, e); time.sleep(5 * (i + 1))


def key(name):
    s = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z]', '', s)


def stichtag(title):
    """'01-10-2026-rnrpp-…' / '1-10-2025-…' / '31-12-2025-…' -> '2026-10-01'"""
    m = re.match(r'(\d{1,2})-(\d{1,2})-(\d{4})', title)
    return f'{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}' if m else None


def rnpp():
    ds = json.loads(get(RNPP_API))
    staende = {}
    for r in ds['resources']:
        t = r.get('title', '')
        if r.get('format', '').lower() != 'csv' or 'population-commune' not in t:
            continue
        d = stichtag(t)
        if not d or d in staende:
            continue
        raw = get(r['url'])
        try:
            txt = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            txt = raw.decode('latin-1')
        rows = {}
        for x in csv.DictReader(io.StringIO(txt), delimiter=';' if txt.count(';') > txt.count(',') else ','):
            x = {k.strip().upper(): (v or '').strip() for k, v in x.items() if k}
            if not x.get('COMMUNE_NOM'):
                continue
            n = lambda k: int(x.get(k) or 0)
            rows[key(x['COMMUNE_NOM'])] = {'name': x['COMMUNE_NOM'], 'fm': n('FEMMES_MINEURES'), 'hm': n('HOMMES_MINEURS'),
                                           'fv': n('FEMMES_MAJEURES'), 'hv': n('HOMMES_MAJEURS')}
        if len(rows) >= 90:
            staende[d] = rows
            print('  RNPP', d, len(rows), 'Gemeinden')
    return staende


def lustat(flow):
    j = json.loads(get(LUSTAT.format(flow=flow)))
    dims = j['data']['structures'][0]['dimensions']['observation']
    pos = {d['id']: i for i, d in enumerate(dims)}
    out = {}
    for k, v in j['data']['dataSets'][0]['observations'].items():
        idx = list(map(int, k.split(':')))
        c = dims[pos['CANTON']]['values'][idx[pos['CANTON']]]
        y = dims[pos['TIME_PERIOD']]['values'][idx[pos['TIME_PERIOD']]]['id']
        if v and v[0] is not None:
            out.setdefault(c['id'], {'name': c['name'], 'w': {}})['w'][y] = v[0]
    return out


def main():
    alt = json.loads(OUT.read_text(encoding='utf-8')) if OUT.exists() else {}
    altg = {key(g['fr']): g for g in alt.get('gemeinden', [])}

    try:
        R = rnpp()
    except Exception as e:
        print('::warning::RNPP nicht geladen:', e); R = {}
    try:
        P, Dn = lustat('DF_X021'), lustat('DF_X020')
    except Exception as e:
        print('::warning::LUSTAT nicht geladen:', e); P, Dn = {}, {}

    if not P and not altg:
        sys.exit('Keine STATEC-Daten und keine alte Datei: Abbruch')

    namen = json.loads((ROOT / 'src/data/gemeinden_namen.json').read_text(encoding='utf-8'))['gemeinden']
    lb = {key(n[0]): n[1] for n in namen}
    W = json.loads((ROOT / 'src/site/data/gemeinden/wahlen2023.json').read_text(encoding='utf-8'))
    wahl = {}
    for g in W.get('gemeinden', []):
        pir = sum(l.get('sitze', 0) for l in g.get('listen', []) if l.get('partei') == 'piraten')
        wahl[key(g['slug'])] = {'slug': g['slug'], 'pir': pir}
    st = json.loads((ROOT / 'src/site/data/gemeinden/status.json').read_text(encoding='utf-8'))
    aktiv = set(st.get('aktiv', []))
    mw = {key(m['slug']): m for m in st.get('mehrheitswahl', [])}

    rn_d = sorted(R) if R else []
    gem = []
    codes = [c for c in P if c[:1].isdigit()] if P else []
    if not codes:   # LUSTAT ausgefallen: Gemeindeliste aus der alten Datei
        codes = [g['code'] for g in alt['gemeinden']]
    for c in sorted(codes):
        a = altg.get(key(P[c]['name'])) if c in P else next(g for g in alt['gemeinden'] if g['code'] == c)
        fr = P[c]['name'] if c in P else a['fr']
        k = key(fr)
        reihe = {y: int(v) for y, v in sorted(P[c]['w'].items())} if c in P else a['statec']
        dichte = Dn.get(c, {}).get('w', {})
        j = max(reihe)
        fl = round(reihe[j] / dichte[j], 2) if dichte.get(j) else (a or {}).get('km2')
        rn = {d: R[d][k] for d in rn_d if k in R[d]}
        if rn:
            q = rn[max(rn)]
            rnpp_v = {d: v['fm'] + v['hm'] + v['fv'] + v['hv'] for d, v in rn.items()}
            ew, minder, frauen = rnpp_v[max(rnpp_v)], q['fm'] + q['hm'], q['fm'] + q['fv']
        else:
            rnpp_v = (a or {}).get('rnpp', {}); ew, minder, frauen = (a or {}).get('ew'), (a or {}).get('minder'), (a or {}).get('frauen')
        wl = wahl.get(k)
        e = {'code': c, 'fr': fr, 'lb': lb.get(k, fr), 'kanton': c[:2], 'wb': WAHLBEZIRK[c[:2]], 'distrikt': DISTRIKT[c[:2]],
             'ew': ew, 'minder': minder, 'frauen': frauen, 'km2': fl, 'statec': reihe, 'rnpp': rnpp_v,
             'pir': wl['pir'] if wl else (len(mw[k].get('piraten', [])) if k in mw else 0),
             'slug': wl['slug'] if wl else (mw[k]['slug'] if k in mw else None)}
        e['aktiv'] = e['slug'] in aktiv
        gem.append(e)
    assert len(gem) == 100, len(gem)
    fehlt = [g['fr'] for g in gem if g['ew'] is None]
    if fehlt:
        print('::warning::ohne RNPP-Wert:', fehlt)

    jahre = sorted({y for g in gem for y in g['statec']})
    out = {'stand_rnpp': max(rn_d) if rn_d else alt.get('stand_rnpp'), 'rnpp_staende': rn_d or alt.get('rnpp_staende', []),
           'statec_jahre': jahre, 'abgerufen': time.strftime('%Y-%m-%d'),
           'quellen': {'rnpp': RNPP_WEB, 'statec': LUSTAT_WEB},
           'kantone': KANTONE, 'gemeinden': gem}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(OUT, len(gem), 'Gemeinden, RNPP', out['stand_rnpp'], 'STATEC', jahre[0], '–', jahre[-1],
          'Summe RNPP', sum(g['ew'] or 0 for g in gem))


if __name__ == '__main__':
    main()
