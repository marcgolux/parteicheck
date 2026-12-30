"""Zusammensetzung der Kommissionen, Delegationen und Organe der Chamber aus Open Data
(data.public.lu, Satz 104 „liste-organes-commissions-et-delegations“, CC0, täglich aktualisiert, Mitgliedschaften ab 2009).

Schreibt <OUT>/kommissionen.json: je Gremium Typ, Titel, Zeitraum und Mitgliedschaften
[Rolle, Name, Partei-ID, von, bis, Profil-ID]. Verwaltungspersonal (Administrateur, Secrétaire général,
Assistant – ohne Fraktion) wird nicht übernommen. Genutzt von src/site/kommissionen.html.
"""
import csv, datetime, io, json, pathlib, sys, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from abgeordnete_import import pid, slug  # gleiche Partei-IDs und Profil-IDs wie die Abgeordnetenseite

API = 'https://data.public.lu/api/1/datasets/liste-organes-commissions-et-delegations/'
PERSONAL = ('administrateur', 'secrétaire général', 'secretaire general', 'assistant')


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'parteicheck-import'}), timeout=300) as r:
        return r.read()


def tag(v):
    v = (v or '').strip()
    return '' if v in ('', 'null') else v[:10]


def run(out):
    out = pathlib.Path(out)
    meta = json.loads(get(API))
    res = sorted([r for r in meta['resources'] if r['format'] == 'csv'], key=lambda r: r['last_modified'])[-1]
    raw = get(res['url'])
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('cp1252')
    gr = {}
    for r in csv.DictReader(io.StringIO(text)):
        rolle = (r.get('rol_intitule') or '').strip()
        partei_roh = (r.get('rattachement_abrv') or '').strip()
        if rolle.lower().startswith(PERSONAL) or partei_roh in ('', 'null'):
            continue
        if 'toutes les commissions' in (r.get('grp_titre') or '').lower():   # Sammelgruppe, kein eigenes Gremium
            continue
        gid = (r.get('grp_id') or '').strip()
        g = gr.setdefault(gid, {'id': gid, 'typ': (r.get('grp_type_nom') or '').strip(), 'titel': ' '.join((r.get('grp_titre') or '').split()),
                                'von': tag(r.get('grp_date_debut')), 'bis': tag(r.get('grp_date_fin')), 'm': []})
        name = ' '.join(f"{r.get('pph_prenom', '')} {r.get('pph_nom', '')}".split())
        g['m'].append([rolle, name, pid(partei_roh) or partei_roh, tag(r.get('rol_date_debut')), tag(r.get('rol_date_fin')), slug(name)])
    for g in gr.values():
        g['m'].sort(key=lambda m: (m[3], m[1]))
    json.dump({'quelle': res['url'], 'quelle_stand': res['last_modified'][:10],
               'stand': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
               'gremien': sorted(gr.values(), key=lambda g: (g['typ'], g['titel']))},
              open(out / 'kommissionen.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    akt = [g for g in gr.values() if not g['bis']]
    print(len(gr), 'Gremien,', len(akt), 'aktuell,', sum(len(g['m']) for g in gr.values()), 'Mitgliedschaften')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
