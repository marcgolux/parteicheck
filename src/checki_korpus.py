"""Suchkorpus für den KI-Chat checki (src/site/checki.php).

Schreibt <out>/data/checki/<typ>.tsv, eine Zeile je Fundstelle:
  partei(en, Komma)\tjahr\tnormalisierter Suchtext\tJSON (Anzeige: typ, datum, partei, text, url, …)
Das PHP-Skript durchsucht diese Dateien zeilenweise, ohne alles auf einmal zu laden.
Die Normalisierung (norm) muss mit checki_norm() in checki.php übereinstimmen.
"""
import json, re, pathlib

MAP = str.maketrans({'à': 'a', 'á': 'a', 'â': 'a', 'ä': 'a', 'ã': 'a', 'å': 'a', 'æ': 'ae', 'ç': 'c', 'è': 'e', 'é': 'e', 'ê': 'e', 'ë': 'e',
                     'ì': 'i', 'í': 'i', 'î': 'i', 'ï': 'i', 'ñ': 'n', 'ò': 'o', 'ó': 'o', 'ô': 'o', 'ö': 'o', 'õ': 'o', 'œ': 'oe', 'ù': 'u',
                     'ú': 'u', 'û': 'u', 'ü': 'u', 'ý': 'y', 'ÿ': 'y', 'ß': 'ss'})


def norm(s):
    return ' '.join(re.sub(r'[^a-z0-9]+', ' ', str(s).lower().translate(MAP)).split())


def _load(p):
    p = pathlib.Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def _clean(s):
    return re.sub(r'[\t\r\n]+', ' ', str(s or '')).strip()


def build(src, out, d):
    """src: Ordner src/, out: Ausgabeordner der Seite (enthält data/chd, data/reden … aus dem täglichen Lauf), d: Stammdaten inkl. quellen/positionen/koalition."""
    data = out / 'data'
    ziel = data / 'checki'
    ziel.mkdir(parents=True, exist_ok=True)
    files = {}
    info = {}   # je Typ: gemeinsame Angaben (Quelle, Hinweis, Link), nicht in jeder Zeile wiederholt

    def add(typ, parteien, datum, suchtext, doc):
        doc = {k: v for k, v in doc.items() if v not in (None, '', [])}
        if datum:
            doc['datum'] = datum
        jahr = (datum or '')[:4]
        p = ','.join(x for x in (parteien if isinstance(parteien, list) else [parteien]) if x)
        line = f"{p}\t{jahr}\t{norm(suchtext)}\t{json.dumps(doc, ensure_ascii=False)}\n"
        files.setdefault(typ, []).append(line)

    themen = {t['id']: t for t in d['themen']}
    quellen = {q['id']: q for q in d['quellen']}

    def seite_url(url, seite):
        return f"{url}#page={seite}" if url and seite and url.lower().split('#')[0].endswith('.pdf') else url

    # Wahlprogramme
    for p in d['positionen']:
        q = quellen[p['quelle']]
        add('programm', q['partei'], str(q.get('datum') or q.get('jahr')), ' '.join([p['zitat'], p.get('kurz', ''), p.get('kurz_lb', ''), p.get('kurz_fr', ''), themen[p['thema']]['name']]),
            {'partei': q['partei'], 'thema': p['thema'], 'quelle': f"{q['typ']} {q['jahr']}: {q['titel']}", 'seite': p.get('seite'),
             'text': _clean(p['zitat']), 'kurz': p.get('kurz'), 'url': seite_url(q.get('url'), p.get('seite'))})

    # Koalitionsabkommen / Regierungserklärungen
    for a in d.get('koalition', []):
        for i in a['items']:
            add('koalition', a['parteien'], a['legislatur'][:4], ' '.join([i['zitat'], i.get('kurz', ''), i.get('kurz_lb', ''), i.get('kurz_fr', ''), themen[i['thema']]['name']]),
                {'partei': a['parteien'], 'legislatur': a['legislatur'], 'art': 'Koalitionsabkommen' if a['typ'] == 'koalition' else 'Regierungserklärung',
                 'thema': i['thema'], 'seite': i.get('seite'), 'text': _clean(i['zitat']), 'kurz': i.get('kurz'), 'url': seite_url(a.get('url'), i.get('seite'))})

    # Chamber: Abstimmungen
    meta = _load(data / 'chd/meta.json') or {}
    gtitel = {g.get('nr'): g.get('titel') for g in _load(data / 'chd/gesetze.json') or []}
    for v in _load(data / 'chd/abstimmungen.json') or []:
        if not v.get('titel') and gtitel.get(v.get('dossier')):     # Titel fehlt im Abstimmungsdatensatz oft → aus den Gesetzentwürfen
            v = dict(v, titel=gtitel[v['dossier']])
        stimmen = '; '.join(f"{p}: " + ', '.join(f"{n} {k}" for k, n in s.items()) for p, s in (v.get('parteien') or {}).items())
        url = f"https://www.chd.lu/fr/dossier/{v['dossier']}" if v.get('dossier') else f"https://www.chd.lu/fr/agenda?startDate={v['datum']}&endDate={v['datum']}"
        add('abstimmung', list((v.get('parteien') or {}).keys()), v['datum'], f"{v.get('titel', '')} {v.get('code', '')} {v.get('art', '')}",
            {'titel': _clean(v.get('titel')), 'code': v.get('code'), 'art': v.get('art'), 'ergebnis': v.get('ergebnis'), 'stimmen': stimmen, 'url': url})

    # Motionen, Resolutionen, Interpellationen
    for m in _load(data / 'chd/motionen.json') or []:
        dossier = re.sub(r'\D', '', m.get('dossier') or '')
        add('motion', m.get('partei'), m.get('depot'), f"{m.get('titel', '')} {m.get('untertyp', '')} {m.get('autoren', '')}",
            {'partei': m.get('partei'), 'art': m.get('untertyp'), 'titel': _clean(m.get('titel')), 'autoren': m.get('autoren'), 'status': m.get('status'),
             'url': f"https://www.chd.lu/fr/dossier/{dossier}" if dossier and 'Interpellation' not in (m.get('dossier') or '') else (meta.get('motions') or {}).get('url')})

    # Gesetzentwürfe
    # Verlauf je Dossier ab 12/2018 (Etat des travaux, pipeline/etat_travaux.py): Staatsrat, Bericht, Abstimmung, Amtsblatt, Berichterstatter
    dos = (_load(data / 'chd/dossiers.json') or {}).get('dossiers', {})
    def verlauf(nr):
        x = dos.get(str(nr))
        if not x:
            return {}
        v = {k: x[k] for k in ('stand', 'depot', 'ce1', 'bericht', 'vote1', 'vote2', 'dispense', 'jo', 'komm_name', 'rapporteure', 'eu') if x.get(k)}
        return {'verlauf': v}
    gnr = set()
    for g in _load(data / 'chd/gesetze.json') or []:
        gnr.add(str(g.get('nr')))
        add('gesetz', '', g.get('depot'), f"{g.get('titel', '')} {g.get('nr', '')} {g.get('autoren', '')}",
            {'nr': g.get('nr'), 'art': g.get('typ'), 'titel': _clean(g.get('titel')), 'autoren': g.get('autoren'), 'status': g.get('status'),
             'erledigt': g.get('erledigt'), 'url': f"https://www.chd.lu/fr/dossier/{g['nr']}" if g.get('nr') else None, **verlauf(g.get('nr'))})
    for nr, x in dos.items():   # Dossiers nach 07/2024 (gesetze.json endet dort) und Nicht-Gesetze (Debatten, Reglement)
        if nr in gnr:
            continue
        add('gesetz', '', x.get('depot'), f"{x.get('titel', '')} {nr} {' '.join(x.get('autoren', []))} {x.get('komm_name', '')}",
            {'nr': nr, 'art': x.get('art'), 'titel': _clean(x.get('titel')), 'autoren': ', '.join(x.get('autoren', [])),
             'url': f"https://www.chd.lu/fr/dossier/{nr}", **verlauf(nr)})
    if dos:
        info['gesetz'] = {'hinweis': 'verlauf (ab 12/2018, Etat des travaux, Stand 03/2025): stand PUB_JO = im Amtsblatt, COMM = in Kommission, VOTE_OK/VOTE_KO = angenommen/abgelehnt, RETIRE = zurückgezogen; ce1 = 1. Gutachten Staatsrat, bericht = Kommissionsbericht, vote1 = 1. Abstimmung, jo = Amtsblatt'}

    # Parlamentarische Fragen; schriftliche ab 2013 mit Wortlaut von Frage und Antwort (data/chd/qp_text, siehe pipeline/qp_texte.py)
    akt = _load(data / 'chd/aktivitaet.json') or {}
    qurl = ((akt.get('quellen') or {}).get('fragen') or {}).get('url')
    bloecke = {}

    def volltext(f):
        if f.get('typ') != 'schriftlich' or not str(f.get('nr', '')).isdigit():
            return None
        key = f"{f.get('leg')}-{int(f['nr']) // 100}"
        if key not in bloecke:
            bloecke[key] = _load(data / f'chd/qp_text/{key}.json') or {}
        t = bloecke[key].get(str(f['nr']))
        return t if t and t.get('d') == f.get('datum') else None

    n_text = 0
    for f in _load(data / 'chd/fragen.json') or []:
        t = volltext(f)
        such = f"{f.get('titel', '')} {' '.join(f.get('autoren') or [])} {' '.join(f.get('an') or [])} {f.get('typ', '')}"
        doc = {'partei': f.get('parteien'), 'nr': f.get('nr'), 'art': f.get('typ'), 'titel': _clean(f.get('titel')), 'autoren': f.get('autoren'), 'an': f.get('an'),
               'beantwortet': f.get('antwort')}
        if t:
            n_text += 1
            such += ' ' + (t.get('f') or '')[:900] + ' ' + (t.get('a') or '')[:900]
            doc.update({'frage': _clean(t.get('f'))[:600], 'antwort': _clean(t.get('a'))[:600], 'antwort_von': t.get('af'),
                        'url': t.get('pa') or t.get('pq'), 'pdf_frage': t.get('pq')})
        add('frage', f.get('parteien') or [], f.get('datum'), such, doc)
    info['frage'] = {'quelle': 'Chamber, Liste der parlamentarischen Fragen (data.public.lu); schriftliche Fragen 2013–2025 mit Auszug aus Frage und Antwort (Volltext im PDF)',
                     'url': qurl, 'mit_wortlaut': n_text}
    if akt.get('qp_jahr'):
        for p, jahre in akt['qp_jahr'].items():
            add('statistik', p, '', f"parlamentarische fragen anzahl aktivitat question parlementaire {p}",
                {'partei': p, 'titel': 'Anzahl parlamentarischer Fragen je Jahr', 'werte': jahre, 'url': qurl})

    # Petitionen an die Chamber (ohne Parteibezug; Ziel/Begründung aus data/chd/petitionen/<nr//100>.json, siehe pipeline/petitionen_import.py)
    pet = _load(data / 'chd/petitionen.json') or {}
    ptexte = {}
    for x in pet.get('petitionen', []):
        nr, datum, titel, typ, status, so, sp, verein, land, th = (x + [None] * 10)[:10]
        blk = ptexte.setdefault(nr // 100, _load(data / f'chd/petitionen/{nr // 100}.json') or {})
        tx = blk.get(str(nr)) or {}
        add('petition', [], datum, f"{titel} {verein or ''} petition petitioun {' '.join(themen.get(i, {}).get('name', '') for i in th or [])} {(tx.get('z') or '')[:600]}",
            {'nr': nr, 'titel': _clean(titel)[:400], 'art': typ, 'status': status, 'unterschriften': (so or 0) + (sp or 0) or None, 'verein': verein,
             'themen': th, 'ziel': _clean(tx.get('z'))[:500], 'url': f'https://www.petitiounen.lu/fr/petition/{nr}'})
    if pet:
        info['petition'] = {'quelle': f"Chamber, petitiounen.lu (Stand {pet.get('web_stand') or pet.get('quelle_stand', '')}) und Open Data",
                            'hinweis': 'status schwelle_ja = 4.500 (seit März 2025: 5.500) Unterschriften erreicht, öffentliche Debatte; umgewandelt = Schwelle verfehlt, als einfache Petition weiterbehandelt',
                            'seite': '/<sprache>/petitionen.html#<nr>'}

    # Reden (Auszüge aus dem Chamberblietchen)
    for f in sorted((data / 'reden').glob('*.json')) if (data / 'reden').exists() else []:
        if f.stem in ('meta', 'personen', 'statistik', 'begruendungen'):
            continue
        for r in _load(f) or []:
            add('rede', r.get('partei'), r.get('datum'), f"{r.get('auszug', '')} {r.get('name', '')} {themen.get(f.stem, {}).get('name', '')}",
                {'partei': r.get('partei'), 'thema': f.stem, 'redner': r.get('name'), 'rolle': r.get('rolle'), 'text': _clean(r.get('auszug'))[:700], 'url': r.get('pdf'),
                 'video': f"https://www.chd.lu/lb/agenda?startDate={r['datum']}&endDate={r['datum']}" if r.get('datum') else None})

    # Abgeordnete: je Person und Legislatur eine Zeile mit Kennzahlen (Profil unter /<sprache>/abgeordnete.html#<id>)
    for f in sorted((data / 'chd/abg').glob('*.json')) if (data / 'chd/abg').exists() else []:
        a = _load(f)
        if not a:
            continue
        reg = '; '.join(f"{r.get('amt')} {r.get('ressort', '')} {r.get('von', '')[:4]}-{(r.get('bis') or 'heute')[:4]}" for r in a.get('regierung', []))
        wechsel = '; '.join(f"{w['datum']}: {w['von']} -> {w['zu']}" for w in a.get('wechsel', []))
        for lid, L in a.get('legislaturen', {}).items():
            ab = L.get('abstimmungen') or {}
            pz = L.get('praesenz') or {}
            partei = next((m.get('partei') for m in L.get('mandat', []) if m.get('partei')), a.get('partei'))
            add('abgeordneter', partei, lid[:4] + '-12-31', f"{a['name']} abgeordneter depute deputéierten profil {partei} {a.get('wahlbezirk', '')} {reg} {wechsel}",
                {'name': a['name'], 'partei': partei, 'legislatur': lid, 'wahlbezirk': a.get('wahlbezirk'), 'aktiv': a.get('aktiv'),
                 'abstimmungen': {k: ab.get(k) for k in ('gesamt', 'ja', 'nein', 'enthaltung', 'abwesend', 'abweichend')} if ab else None,
                 'praesenz_sitzungen': pz or None, 'qp': L.get('qp'), 'motionen': L.get('motionen'), 'redeauszuege': L.get('reden'),
                 'regierungsaemter': reg, 'parteiwechsel': wechsel, 'erklaerungen_finanzen': len(a.get('finanzen', {}).get('erklaerungen', [])),
                 'url': f"https://parteicheck.lu/lb/abgeordnete.html#{a['id']}"})
    info['abgeordneter'] = {'hinweis': 'Einzelstimmen ab 10/2002 (bis 2021 aus den Sitzungsberichten gelesen), Präsenz 07/2019-03/2025; Regierungsämter und Finanzerklärungen nur für aktuelle Abgeordnete (chd.lu-Profil).'}

    # Gemeinderäte mit Piraten-Vertretung
    for f in sorted((data / 'gemeinden').glob('*.json')) if (data / 'gemeinden').exists() else []:
        g = _load(f)
        if not isinstance(g, dict) or 'sitzungen' not in g:
            continue
        for s in g['sitzungen']:
            for p in s.get('punkte', []):
                if p.get('personal'):
                    continue
                add('gemeinde', list((p.get('parteien') or {}).keys()), s.get('datum'), f"{g['gemeinde']} {p.get('rubrik', '')} {p.get('titel', '')} {p.get('entscheidung', '')}",
                    {'gemeinde': g['gemeinde'], 'titel': _clean(p.get('titel')), 'rubrik': p.get('rubrik'), 'entscheidung': _clean(p.get('entscheidung')),
                     'stimmen_parteien': p.get('parteien'), 'ergebnis': p.get('ergebnis'), 'url': s.get('url')})
    w = _load(data / 'gemeinden/wahlen2023.json')
    if w:
        for g in w.get('gemeinden', []):
            add('gemeinde', [l.get('partei') for l in g.get('listen', [])], '2023-06-11', f"{g['name']} gemeindewahlen 2023 elections communales resultat",
                {'gemeinde': g['name'], 'titel': 'Gemeindewahlen 2023, Ergebnis', 'listen': [{k: l.get(k) for k in ('liste', 'partei', 'prozent', 'sitze')} for l in g.get('listen', [])], 'url': g.get('url')})

    # STATEC-/Observatoire-Zeitreihen
    st = _load(data / 'statec/reihen.json')
    if st:
        for r in st.get('reihen', []):
            add('statistik', '', '', f"{r.get('titel', '')} {r.get('einheit', '')} {themen.get(r.get('thema'), {}).get('name', '')} {r.get('quelle', '')} statec statistik",
                {'titel': r.get('titel'), 'thema': r.get('thema'), 'einheit': r.get('einheit'), 'hinweis': r.get('hinweis'), 'quelle': r.get('quelle'),
                 'werte': r.get('werte'), 'url': r.get('url')})

    # Einwohner je Gemeinde (einwohner.html): RNPP aktuell + STATEC 1. Januar
    ew = _load(data / 'statec/einwohner.json')
    if ew:
        k = ew.get('kantone', {})
        for g in ew.get('gemeinden', []):
            add('statistik', '', '', f"{g['fr']} {g['lb']} einwohner habitants awunner population gemeinde commune {k.get(g['kanton'], '')} {g['wb']} statec rnpp",
                {'titel': f"Einwohner {g['fr']} ({g['lb']})", 'kanton': k.get(g['kanton']), 'wahlbezirk': g['wb'],
                 'einwohner': g.get('ew'), 'stand': ew.get('stand_rnpp'), 'minderjaehrige': g.get('minder'), 'flaeche_km2': g.get('km2'),
                 'statec_1_januar': g.get('statec'), 'quelle': 'RNPP (CTIE, data.public.lu) und STATEC LUSTAT DF_X021',
                 'url': 'https://parteicheck.lu/lb/einwohner.html'})

    # Staatsfinanzen
    for name, titel in (('cofog', 'Staatsausgaben nach Aufgabe (COFOG)'), ('schulden', 'Staatsschulden')):
        b = _load(data / f'budget/{name}.json')
        if not b:
            continue
        if name == 'cofog':
            for r in b.get('reihen', []):
                add('budget', '', '', f"{r.get('titel', '')} ausgaben depenses budget staatshaushalt cofog {themen.get(r.get('thema'), {}).get('name', '')}",
                    {'titel': f"{titel}: {r.get('titel')}", 'einheit': 'Mio. EUR', 'werte': r.get('mio_eur'), 'quelle': b.get('quelle'), 'hinweis': b.get('hinweis'), 'url': b.get('url')})
        else:
            add('budget', '', '', 'staatsschulden schulden dette publique verschuldung maastricht',
                {'titel': titel, 'mio_eur': b.get('mio_eur'), 'pct_bip': b.get('pct_bip'), 'quelle': b.get('quelle'), 'url': b.get('url')})
    mi = _load(data / 'budget/ministerien.json')
    if mi:
        for art in ('ist', 'budget'):
            for jahr, j in (mi.get(art) or {}).items():
                for m in j.get('ministerien', []):
                    add('budget', '', f"{jahr}", f"{m.get('name', '')} {m.get('ressort', '')} ministere ministerium budget ausgaben depenses",
                        {'titel': f"{m.get('name')} ({'Ist-Ausgaben' if art == 'ist' else 'Budget'} {jahr})", 'eur': m.get('eur')})
        info['budget_ministerien'] = {'quelle': mi.get('quelle'), 'hinweis': mi.get('hinweis'), 'url': 'https://data.public.lu/fr/datasets/?q=budget'}

    for typ, lines in files.items():
        (ziel / f'{typ}.tsv').write_text(''.join(lines), encoding='utf-8')
    stand = {k: len(v) for k, v in files.items()}
    (ziel / 'stand.json').write_text(json.dumps({'typen': stand, 'info': info, 'chd': meta.get('importiert')}, ensure_ascii=False), encoding='utf-8')
    return stand
