"""Stand der parlamentarischen Dossiers seit der Legislatur 2018 aus Open Data (data.public.lu, Satz 121 „etat-des-travaux“, CC0).

Schreibt <OUT>/dossiers.json: je Dossiernummer Art, Stand, Verlaufsdaten (Hinterlegung, Gutachten Staatsrat,
Kommissionsbericht, Abstimmung, Amtsblatt), Kommission(en), Berichterstatter und Autoren.
Genutzt von abgeordnete_import.py (Berichterstatter je Abgeordnetem, Stand der Gesetze) und src/checki_korpus.py.
XLSX ohne Zusatzpakete (sharedStrings + sheet1). Läuft nur, wenn sich die Quelldatei geändert hat.
"""
import datetime, html, io, json, pathlib, re, sys, urllib.request, zipfile

API = 'https://data.public.lu/api/1/datasets/etat-des-travaux/'
VERSION = 1
# Spalten laut Blatt LISTE_COLONNES
SP = {'nr': 'A', 'art': 'B', 'titel': 'C', 'stand': 'D', 'eu': 'E', 'depot': 'G', 'ce1': 'J', 'ce_letzt': 'K', 'rapp1': 'L',
      'bericht': 'O', 'vote1': 'S', 'vote2': 'T', 'dispense': 'U', 'jo': 'AA', 'autoren': 'AC', 'komm': 'AE', 'rapporteure': 'AI',
      'komm_name': 'AP', 'amdt_gvt': 'AM', 'amdt_komm': 'AN'}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'parteicheck-import'}), timeout=300) as r:
        return r.read()


def xlsx_zeilen(daten):
    z = zipfile.ZipFile(io.BytesIO(daten))
    ss = []
    if 'xl/sharedStrings.xml' in z.namelist():
        for si in re.findall(r'<si>(.*?)</si>', z.read('xl/sharedStrings.xml').decode('utf-8'), re.S):
            ss.append(html.unescape(''.join(re.findall(r'<t[^>]*>(.*?)</t>', si, re.S))))
    x = z.read('xl/worksheets/sheet1.xml').decode('utf-8')
    for r in re.findall(r'<row[^>]*>(.*?)</row>', x, re.S):
        row = {}
        for c in re.finditer(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
            col, attr, body = c.groups()
            body = body or ''
            v = re.search(r'<v>(.*?)</v>', body, re.S)
            t = re.search(r'<t[^>]*>(.*?)</t>', body, re.S)
            if 't="s"' in attr and v:
                row[col] = ss[int(v.group(1))]
            elif t:
                row[col] = html.unescape(t.group(1))
            elif v:
                row[col] = html.unescape(v.group(1))
        yield row


def datum(v):
    v = (v or '').strip()
    if re.fullmatch(r'\d{5}(\.\d+)?', v):
        return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(v)))).isoformat()
    m = re.match(r'(\d\d)/(\d\d)/(\d{4})', v)
    return f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else ''


def namen(v):
    return [a.strip() for a in re.split(r'[|;]', v or '') if a.strip()]


def run(out):
    out = pathlib.Path(out)
    meta = json.loads(get(API))
    res = sorted([r for r in meta['resources'] if r['format'] == 'xlsx'], key=lambda r: r['last_modified'])[-1]
    ziel = out / 'dossiers.json'
    try:
        alt = json.loads(ziel.read_text(encoding='utf-8'))
        if alt.get('quelle') == res['url'] and alt.get('version') == VERSION:
            print('Etat des travaux: Quelle unverändert')
            return
    except Exception:
        pass
    d = {}
    for i, r in enumerate(xlsx_zeilen(get(res['url']))):
        g = lambda k: (r.get(SP[k]) or '').strip()
        nr = g('nr')
        if i == 0 or not nr.isdigit():
            continue
        titel = ' '.join(g('titel').replace('¯', ' ').split()).lstrip('.').strip()
        d[nr] = {'art': g('art'), 'stand': g('stand').strip('.') or '', 'eu': g('eu') == 'OUI', 'titel': titel[:300],
                 'depot': datum(g('depot')), 'ce1': datum(g('ce1')), 'ce_letzt': datum(g('ce_letzt')), 'rapp1': datum(g('rapp1')),
                 'bericht': datum(g('bericht')), 'vote1': datum(g('vote1')), 'vote2': datum(g('vote2')), 'dispense': datum(g('dispense')),
                 'jo': datum(g('jo')), 'autoren': namen(g('autoren')), 'komm': g('komm'), 'komm_name': ' '.join(g('komm_name').split())[:160],
                 'rapporteure': namen(g('rapporteure'))}
        d[nr] = {k: v for k, v in d[nr].items() if v not in ('', [], False)}
    deps = [x['depot'] for x in d.values() if x.get('depot')]
    json.dump({'version': VERSION, 'quelle': res['url'], 'quelle_stand': res['last_modified'][:10],
               'stand': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
               'von': min(deps) if deps else '', 'bis': max(deps) if deps else '', 'dossiers': d},
              open(ziel, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(len(d), 'Dossiers (Etat des travaux)')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
