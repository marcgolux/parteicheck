#!/usr/bin/env python3
"""Staatliche Pressehilfe je Publikation für die Presserevue (presse.html).

Quelle: data.public.lu, Datensatz "Aide à la presse JJJJ" des Service des médias (SMC). Die Excel-Datei
enthält je Publikation die jährlich ausgezahlten Beträge ab 2010, getrennt nach Regime:
  - Maintien du pluralisme (bis 15.08.2021 alte Pressehilfe je Seite, danach Gesetz vom 30.07.2021 je Journalist)
  - Promotion du pluralisme (neue Titel)
  - Éducation aux médias
Jedes Jahr erscheint ein neuer Datensatz (Slug aide-a-la-presse-JJJJ); genommen wird der neueste.
Läuft jährlich in GitHub Actions (pressehilfe.yml auf main) und schreibt src/site/data/pressehilfe/pressehilfe.json.

  python pipeline/pressehilfe_import.py [--datei lokal.xlsx]
"""
import argparse, datetime, io, json, pathlib, re, urllib.request

import openpyxl

ROOT = pathlib.Path(__file__).resolve().parent.parent
ZIEL = ROOT / 'src/site/data/pressehilfe/pressehilfe.json'
UA = {'User-Agent': 'parteicheck-pressehilfe-import/1.0'}
SUCHE = 'https://data.public.lu/api/1/datasets/?q=aide+presse&page_size=50'
BILAN = ('https://data.public.lu/fr/datasets/bilan-de-la-loi-du-30-juillet-2021-relative-a-un-regime-daides-'
         'en-faveur-du-journalisme-professionnel/')
CR = 'https://data.public.lu/fr/datasets/comptes-rendus-des-commissions-promotion-de-la-presse-ecrite-aide-a-la-presse/'

REGIME = {'maintien du pluralisme': 'maintien', 'promotion du pluralisme': 'promotion', 'éducation aux médias': 'education'}

# Publikation (wie in der Datei, kleingeschrieben) -> Medium der Presserevue (src/data/presse_quellen.json)
QUELLE = {
    'luxemburger wort': 'wort', 'wort.lu/de': 'wort', 'wort.lu/fr': 'wort',
    'tageblatt': 'tageblatt', 'tageblatt.lu': 'tageblatt',
    "l'essentiel": 'lessentiel', 'lessentiel fr': 'lessentiel', 'lessentiel de': 'lessentiel-de',
    'lëtzebuerger journal': 'journal', 'journal.lu': 'journal',
    'lëtzebuerger land': 'land', 'woxx': 'woxx', 'woxx.lu': 'woxx', 'reporter.lu': 'reporter',
    'luxtimes.lu': 'luxtimes', 'virgule.lu': 'virgule', 'contacto.lu': 'contacto',
}


def get(url, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def neuester_datensatz():
    d = json.loads(get(SUCHE))
    kand = []
    for x in d['data']:
        m = re.fullmatch(r'aide-a-la-presse-(\d{4})', x['slug'])
        if m:
            xs = [r for r in x['resources'] if r['url'].lower().endswith(('.xlsx', '.xls'))]
            if xs:
                kand.append((int(m.group(1)), x, xs[0]))
    if not kand:
        raise SystemExit('Kein Datensatz aide-a-la-presse-JJJJ mit Excel-Datei gefunden')
    jahr, ds, res = max(kand, key=lambda k: k[0])
    return ds['page'], res['url'], get(res['url'])


def betrag(v):
    """Zahl -> (Betrag, None); Text wie „100000 (versé en 2020)“ -> (None, Text) als Notiz."""
    if v is None or v == '':
        return None, None
    if isinstance(v, (int, float)):
        return round(float(v), 2), None
    return None, str(v).strip()


def lesen(inhalt):
    ws = openpyxl.load_workbook(io.BytesIO(inhalt), data_only=True).active
    regime, spalten, titel, notizen, alle_jahre = None, None, [], [], set()
    for z in ws.iter_rows(values_only=True):
        if z[0] and str(z[0]).strip().lower() in REGIME:
            regime, spalten = REGIME[str(z[0]).strip().lower()], None
            continue
        if z[0]:          # z. B. „Total d'aide de toutes les publications…“: Ende der Regime-Blöcke
            regime = None
            continue
        if regime is None or z[1] is None:
            continue
        name = str(z[1]).strip()
        if name.lower() == 'publication':
            # Jahresspalten; 2021 gibt es geteilt (alt/neu) und als „Total 2021“ -> Gesamt nehmen
            spalten = {}
            for i, k in enumerate(z):
                k = str(k or '').strip()
                if re.fullmatch(r'\d{4}', k):
                    spalten[i] = k
                elif re.fullmatch(r'total \d{4}', k.lower()):
                    spalten[i] = k[-4:]
            alle_jahre |= set(spalten.values())
            continue
        if not spalten or name.lower().startswith('total'):
            continue
        werte = {}
        for i, j in spalten.items():
            b, notiz = betrag(z[i])
            if b:             # 0 = nichts ausgezahlt
                werte[j] = b
            elif notiz:
                notizen.append(f'{name} {j}: {notiz}')
        if any(werte.values()):
            titel.append({'name': name, 'regime': regime, 'q': QUELLE.get(name.lower()),
                          'werte': {j: werte[j] for j in sorted(werte)}})
    jahre = sorted(alle_jahre)
    summe = {j: round(sum(t['werte'].get(j, 0) for t in titel), 2) for j in jahre}
    return jahre, titel, summe, notizen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--datei')
    a = ap.parse_args()
    if a.datei:
        seite, datei, inhalt = None, a.datei, pathlib.Path(a.datei).read_bytes()
    else:
        seite, datei, inhalt = neuester_datensatz()
    jahre, titel, summe, notizen = lesen(inhalt)
    if len(titel) < 10 or not jahre:
        raise SystemExit(f'Unerwartete Struktur: {len(titel)} Titel, Jahre {jahre}')
    out = {
        'stand': datetime.date.today().isoformat(),
        'quelle': {'seite': seite, 'datei': datei, 'bilan': BILAN, 'protokolle': CR},
        'jahre': jahre, 'summe': summe, 'titel': titel, 'notizen': notizen,
    }
    ZIEL.parent.mkdir(parents=True, exist_ok=True)
    ZIEL.write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f'{len(titel)} Titel, {jahre[0]}–{jahre[-1]}, {jahre[-1]}: {summe[jahre[-1]]:,.0f} € -> {ZIEL}')


if __name__ == '__main__':
    main()
