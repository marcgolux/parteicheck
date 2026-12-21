"""Kommunale Ebene: Gemeindewahlen 2023 (elections.public.lu) und Gemeinderatsbeschlüsse.

Aufruf: python3 pipeline/gemeinden_import.py [ausgabeordner] [--wahlen]   (Standard: src/site/data/gemeinden)
  --wahlen  Wahlergebnisse 2023 neu laden (sonst bleibt wahlen2023.json, die Ergebnisse ändern sich nicht)

Schreibt
  wahlen2023.json  – alle Gemeinden mit Verhältniswahl, in denen eine Piraten-Liste antrat (Listen, Sitze, Gewählte)
  petange.json     – Sitzungen des Gemeinderats Pétange seit 2023 mit Beschlüssen, Stimmverhältnis je Partei, Audio, Video
  sanem.json       – Sitzungen des Gemeinderats Sanem seit Juli 2023 (Procès-verbal des votes, PDF; Stimmen je Mitglied)
  budgets.json     – Gemeindebudgets aus den PDFs der Gemeindeseiten (pipeline/gemeinden_budget.py, --nur=budget)

Quellen: elections.public.lu (Ergebnisse, amtlich, vorläufig); petange.lu (Rubrik "Séances du conseil communal").
robots.txt beider Seiten erlaubt den Abruf. Abruf höflich: eine Anfrage nach der anderen, Pause dazwischen.
Annahmen sind im JSON markiert (Feld "annahmen").
"""
import datetime, html, json, pathlib, re, sys, time, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
OUT = pathlib.Path(ARGS[0]) if ARGS else ROOT / 'src/site/data/gemeinden'
WAHLEN_NEU = '--wahlen' in sys.argv
NUR = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--nur=')), None)  # z. B. --nur=sanem
UA = 'parteicheck.lu-import/1.0 (+https://parteicheck.lu)'
WAHL = 'https://elections.public.lu'


def get(url, tries=2):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'de,fr'})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read().decode('utf-8', 'replace')
            time.sleep(2)
            return data
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            print('Fehler, neuer Versuch:', url, e, file=sys.stderr)
            time.sleep(10)


def txt(s):
    s = re.sub(r'<[^>]+>', ' ', s)
    s = html.unescape(s).replace('​', '').replace('\xa0', ' ')
    return re.sub(r'\s+', ' ', s).strip()


# ---------------------------------------------------------------- Parteinamen
PARTEI_RE = [
    ('piraten', r'pirat'),
    ('greng', r'd[ée]i gr[ée]ng|gr[ée]ng'),
    ('lenk', r'd[ée]i l[ée]nk'),
    ('lsap', r'lsap|sozialisten'),
    ('csv', r'\bcsv\b'),
    ('dp', r'\bdp\b|demokratesch'),
    ('adr', r'\badr\b'),
    ('kpl', r'\bkpl\b'),
    ('fokus', r'fokus'),
    ('konservativ', r'konservativ'),
]


def partei_id(s):
    s = s.lower()
    for pid, rx in PARTEI_RE:
        if re.search(rx, s):
            return pid
    return None


# ---------------------------------------------------------------- Wahlen 2023
def wahl_gemeinde(slug):
    url = f'{WAHL}/de/elections-communales/2023/resultats/communes/{slug}.html'
    h = get(url)
    m = re.search(r'<h1[^>]*>\s*([^<]+?)\s*</h1>\s*<div[^>]*>\s*\((Verhältniswahl|Mehrheitswahl)\)', h)
    g = {'slug': slug, 'name': html.unescape(m.group(1)) if m else slug, 'wahlsystem': m.group(2) if m else None,
         'url': url, 'sitze': None, 'waehler': None, 'listen': []}
    m = re.search(r'Gemeinderäte:\s*(\d+)', h)
    g['sitze'] = int(m.group(1)) if m else None
    m = re.search(r'Eingeschriebene Wähler\s*<b>([\d\s ]+)</b>', h)
    g['waehler'] = int(re.sub(r'\D', '', m.group(1))) if m else None
    teile = re.split(r'id="suffrages-id-', h)[1:]
    for t in teile:
        lid = t.split('"', 1)[0]
        label = txt(re.search(r'<span[^>]*>(.*?)</span>', t, re.S).group(1))
        tds = [txt(x) for x in re.findall(r'<td[^>]*>(.*?)</td>', t.split('Kandidaten 2023')[0], re.S)]
        sitze = re.search(r'<span[^>]*>\s*(\d+)\s*</span>\s*<svg', t)
        gew = [txt(x) for x in re.findall(r'Gewählt\s*</span>\s*</span>(.*?)</th>', t, re.S)]
        num = lambda s: int(re.sub(r'\D', '', s)) if re.sub(r'\D', '', s) else None  # noqa: E731
        g['listen'].append({
            'liste': label, 'partei': partei_id(label + ' ' + lid), 'stimmen': num(tds[2]) if len(tds) > 2 else None,
            'prozent': float(tds[3].replace('%', '').replace(',', '.')) if len(tds) > 3 and tds[3] else None,
            'sitze': int(sitze.group(1)) if sitze else 0, 'gewaehlt': gew})
    return g


def wahlen2023():
    h = get(f'{WAHL}/de/elections-communales/2023/resultats.html')
    slugs = sorted(set(re.findall(r'/de/elections-communales/2023/resultats/communes/([a-z0-9-]+)\.html', h)))
    print(len(slugs), 'Gemeinden auf elections.public.lu')
    res = []
    for s in slugs:
        try:
            h = get(f'{WAHL}/de/elections-communales/2023/resultats/communes/{s}.html')
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f'elections.public.lu nicht erreichbar ({s}): {e}')
        if not re.search(r'suffrages-id-[^"]*pirat', h, re.I):
            continue
        g = wahl_gemeinde(s)
        for lang in ('fr', 'lb'):  # Gemeindename in der jeweiligen Sprache
            try:
                hl = get(f'{WAHL}/{lang}/elections-communales/2023/resultats/communes/{s}.html')
                m = re.search(r'<h1[^>]*>\s*([^<]+?)\s*</h1>', hl.split('<main', 1)[-1])
                if m:
                    g['name_' + lang] = html.unescape(m.group(1))
            except Exception as e:  # noqa: BLE001
                print('Name', lang, s, e, file=sys.stderr)
        res.append(g)
        p = next((l for l in g['listen'] if l['partei'] == 'piraten'), None)
        print(' ', g['name'], 'Piraten:', p and p['sitze'], 'Sitze')
    return res


# ---------------------------------------------------------------- Gemeinderat Pétange
BLOCK = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li'}


class Bloecke(HTMLParser):
    """Zerlegt die Seite in Textblöcke; merkt sich Sitzungs-Anker (div id=Zahl), Audio- und Videolinks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ev, self.buf, self.tiefe, self.anker, self.skip, self.audio = [], [], 0, None, 0, 0

    def flush(self):
        t = re.sub(r'\s+', ' ', ''.join(self.buf).replace('​', '').replace('\xa0', ' ')).strip()
        if t:
            self.ev.append(('text', t, self.anker))
        self.buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ('script', 'style'):
            self.skip += 1
        if tag == 'div' and (a.get('id') or '').isdigit():
            self.anker = int(a['id'])
        if tag in ('audio', 'source') and a.get('src') and '.mp3' in a['src']:
            self.ev.append(('audio', a['src'].split('?')[0], self.anker))
        if tag == 'audio':
            self.audio += 1
        if tag == 'a' and re.search(r'youtu', a.get('href') or ''):
            self.ev.append(('video', a['href'], self.anker))
        if tag in BLOCK:
            self.flush()
        if tag == 'br':
            self.buf.append(' ')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.skip -= 1
        if tag == 'audio':
            self.audio -= 1
        if tag in BLOCK:
            self.flush()

    def handle_data(self, d):
        if not self.skip and not self.audio:
            self.buf.append(d)


PERS_RE = re.compile(r'([A-ZÀ-Ý][\wÀ-ÿ\'’ .-]+?)\s*\(([^)]+)\)')


def anwesende(zeilen):
    """'Halsdorf Jean-Marie (CSV) – bourgmestre Mertzig Romain (LSAP); … – échevins …' -> Liste."""
    s = ' '.join(zeilen)
    out = []
    # Rollen-Abschnitte: Text vor '– bourgmestre', '– échevins', '– conseillers communaux'
    pos = 0
    for m in re.finditer(r'[–-]\s*(bourgmestre|échevins?|conseillers communaux)', s):
        abschnitt, rolle = s[pos:m.start()], m.group(1)
        rolle = {'bourgmestre': 'Bürgermeister', 'conseillers communaux': 'Gemeinderat'}.get(rolle, 'Schöffe')
        for pm in PERS_RE.finditer(abschnitt):
            name = re.sub(r'^(et|;|,)\s*', '', pm.group(1).strip(' ;,–-')).strip()
            pid = partei_id(pm.group(2))
            if pid and name:
                out.append({'name': name, 'partei': pid, 'rolle': rolle})
        pos = m.end()
    return out


STIMM_RE = re.compile(r'(\d+)\s*(?:voix|vois)?\s*[«‘\'"“]*\s*(oui|non|abstentions?)\s*[»’\'"”]*\s*(?:\(([^)]*)\))?', re.I)


def stimmen(e, anw):
    """Liest das Stimmverhältnis aus dem Beschlusstext."""
    el = e.lower()
    r = {'ergebnis': None, 'einstimmig': False, 'ja': None, 'nein': 0, 'enthaltung': 0, 'parteien': {}}
    if re.search(r'unanim', el):
        r.update(ergebnis='angenommen', einstimmig=True)
    elif re.search(r'rejet|refus', el):
        r['ergebnis'] = 'abgelehnt'
    elif re.search(r'^\s*(décision\s*:?\s*)?(accord|approuv)|\bvoix\b|\bvois\b', el):
        r['ergebnis'] = 'angenommen'
    if re.search(r'vote secret|bulletin|\(élue?\)|– élue?', el):
        r['geheim'] = True
    for m in STIMM_RE.finditer(e):
        n, art, wer = int(m.group(1)), m.group(2).lower(), m.group(3) or ''
        art = 'ja' if art == 'oui' else 'nein' if art == 'non' else 'enthaltung'
        r[art] = (r[art] or 0) + n
        for teil in re.split(r',|\bet\b|/', wer):
            pid = partei_id(teil)
            if not pid:  # Personenname -> Partei aus Anwesenheitsliste
                nm = re.sub(r'^(M\.|Mme\.?|Monsieur|Madame)\s*', '', teil.strip()).split('–')[0].strip().lower()
                if nm:
                    pid = next((a['partei'] for a in anw if nm in a['name'].lower() or a['name'].lower().split()[0] == nm.split()[-1]), None)
            if pid:
                r['parteien'][pid] = art
    return r


THEMEN_EXTRA = {  # kommunale Begriffe zusätzlich zu stichworte_fr (eigene Annahme)
    'wohnen': ['lotissement', 'morcellement', "plan d'aménagement particulier", 'plan d’aménagement particulier', 'pap ', 'préemption', 'zone prioritaire d’habitation', 'logement'],
    'steuern': ['impôt foncier', 'impôt commercial', 'taux multiplicateur', 'taxe'],
    'mobilitaet': ['circulation', 'stationnement', 'parking', 'horodateur', 'parcage', 'tram', 'bus', 'mobilité'],
    'kaufkraft': ['tarifs', 'règlement général des tarifs', 'service eau', 'canalisation'],
    'klima': ['climat', 'photovolta', 'cogénération', 'énergie', 'chauffage urbain'],
    'bildung': ['école', 'enseignement', 'scolaire', 'maison relais', 'crèche'],
    'zuwanderung': ['accueil', 'intégration', 'vivre-ensemble', 'interculturel', 'réfugi', 'onA', "office national de l'accueil", 'office national de l’accueil'],
    'demokratie': ['congé politique', 'indemnités', 'jetons de présence', 'temps de parole', 'caméras dans la salle des séances'],
    'gesundheit': ['hôpital', 'santé', 'médecin', 'soins'],
    'digital': ['informatique', 'numérique', 'digital'],
}
WORT_AUS = {'route'}  # kommunal meist Adressangabe ("route de Longwy"), nicht Verkehrspolitik


def themen_fuer(titel, themen):
    t = ' ' + titel.lower() + ' '
    out = []
    for th in themen:
        worte = [w.lower().strip() for w in th.get('stichworte_fr', []) if w.lower().strip() not in WORT_AUS]
        worte += [w.lower().strip() for w in THEMEN_EXTRA.get(th['id'], [])]
        # Wortanfang muss passen ("soins" nicht in "besoins")
        if any(re.search(r'(?<![a-zà-ÿ])' + re.escape(w), t) for w in worte):
            out.append(th['id'])
    return out


_N = r"[A-ZÀ-Ý][\wÀ-ÿ'’-]*(?:\s+(?:[A-ZÀ-Ý][\wÀ-ÿ'’-]*|d[aeo]s?|De|Da|Do|Van|von))*"
NAME_RE = re.compile(r"\b(M\.|Mme\.?|MM\.|Mmes|Monsieur|Madame)\s+" + _N + r"(?:\s+et\s+(?!de\b|d’|la\b|le\b)" + _N + r")?")


def ohne_privatnamen(titel, ratsmitglieder=()):
    """Namen von Privatpersonen (Grundstücksgeschäfte u. ä.) im Titel durch Platzhalter ersetzen.
    Firmen bleiben; Gemeinderatsmitglieder ("conseiller M. …") bleiben."""
    def rep(m):
        if re.search(r'(conseill\w*|échevin\w*|bourgmestre)\s*$', titel[:m.start()], re.I):
            return m.group(0)
        if any(re.search(r'(?<![a-z])' + re.escape(n) + r'(?![a-z])', m.group(0).lower()) for n in ratsmitglieder):
            return m.group(0)  # Ratsmitglieder sind keine Privatpersonen
        return '[Privatperson]'
    t = NAME_RE.sub(rep, titel)
    return re.sub(r'\[Privatperson\](?:\s*(?:,|et|et de)\s*\[Privatperson\])+', '[Privatpersonen]', t)


PERSONAL = re.compile(r'nomination|démission|classement|avancement|promotion|réduction de la durée|service provisoire|réaffectation|dérogation au règlement d.occupation|engagement|mise à la retraite|personnel enseignant|liste d.ancienneté', re.I)


def petange(themen, jahre):
    sitzungen = []
    for j in jahre:
        url = f'https://petange.lu/administration/seances-du-conseil-communal/{j}-2/'
        try:
            h = get(url)
        except Exception as e:  # noqa: BLE001
            print('übersprungen', url, e, file=sys.stderr)
            continue
        p = Bloecke(); p.feed(h); p.flush()
        s = item = rubrik = None
        modus = None
        for typ, t, anker in p.ev:
            if typ == 'audio':
                if item is not None and not item.get('audio'):
                    item['audio'] = t
                continue
            if typ == 'video':
                if s is not None and not s.get('video'):
                    s['video'] = t
                continue
            m = re.match(r'Séance du conseil communal du (\d\d)\.(\d\d)\.(\d{4})', t)
            if m:
                s = {'datum': f'{m[3]}-{m[2]}-{m[1]}', 'url': f'{url}#{anker}' if anker else url, '_anw': [], 'punkte': []}
                sitzungen.append(s); item = None; rubrik = None; modus = None
                continue
            if s is None:
                continue
            if re.match(r'Présents', t):
                modus = 'anw'; continue
            if modus == 'anw':
                if re.match(r'Absents|Excusés|Ordre du', t) or len(s['_anw']) > 5:
                    modus = None
                else:
                    s['_anw'].append(t)
                    if 'conseillers communaux' in t:
                        modus = None
                    continue
            if modus == 'mehr' and item is not None:
                if re.match(r'^\d+(\.\d+)*\.?$', t) or re.match(r'^\d+\)', t):
                    modus = None
                else:
                    item['entscheidung'] = (item['entscheidung'] + ' ' + t).strip(); continue
            m = re.match(r'^(\d+)\)\s*(.+)$', t)
            if m and len(t) < 90:
                rubrik = m[2]; continue
            m = re.match(r'^(\d+(?:\.\d+)*)\.?$', t)
            if m:
                item = {'nr': m[1], 'rubrik': rubrik, 'titel': '', 'entscheidung': ''}; s['punkte'].append(item); continue
            m = re.match(r'^(\d+(?:\.\d+)+)\.\s*(.+)$', t)
            if m:
                item = {'nr': m[1], 'rubrik': rubrik, 'titel': m[2], 'entscheidung': ''}; s['punkte'].append(item); continue
            if item is not None and not item['titel']:
                if re.match(r'Lecteur audio', t):
                    continue
                item['titel'] = t; continue
            if item is not None and re.match(r'D[ée]s?cisions?', t):
                rest = re.sub(r'^D[ée]s?cisions?\s*[:–-]?\s*', '', t)
                item['entscheidung'] = rest
                if not rest:
                    modus = 'mehr'
                continue
            if item is not None and not item['entscheidung'] and re.match(r'(Accord|\d+ voix|La résolution|Il (en )?est pris acte|Le conseil communal a décidé)', t):
                item['entscheidung'] = t
    # Nachbearbeitung
    for s in sitzungen:
        anw = anwesende(s.pop('_anw'))
        s['anwesend'] = anw
        present = sorted({a['partei'] for a in anw})
        punkte = []
        for it in s['punkte']:
            if not it['titel'] or re.match(r'Lecteur audio', it['titel']):
                continue
            it['titel'] = ohne_privatnamen(re.sub(r'\s*[–-]\s*(décisions?|information|avis)\.?\s*$', '', it['titel']))
            e = it['entscheidung']
            personal = it.get('rubrik') and re.search(r'personnel', it['rubrik'], re.I) or PERSONAL.search(it['titel'])
            if personal:
                # Personalien: keine Namen von Gemeindebediensteten übernehmen, nicht in Parteiauswertung
                it['personal'] = True
                it['entscheidung'] = ''
                it['themen'] = []
                punkte.append(it)
                continue
            if e:
                st = stimmen(e, anw)
                if st['ergebnis'] and not st.get('geheim'):
                    pos = {}
                    for pid in present:
                        pos[pid] = st['parteien'].get(pid, 'ja' if st['ergebnis'] == 'angenommen' else 'nein')
                    if any(v != 'ja' for v in pos.values()) or st['ergebnis'] == 'abgelehnt':
                        it['parteien'] = pos
                        it['parteien_genannt'] = sorted(st['parteien'])
                    else:
                        st['einstimmig'] = True  # alle Abstimmenden dafür (Abwesende/Befangene zählen nicht)
                it['ergebnis'] = st['ergebnis'] or ('Kenntnisnahme' if re.search(r'pris acte|titre d.information', e) else None)
                it['einstimmig'] = st['einstimmig']
                if st['ja'] is not None or st['nein'] or st['enthaltung']:
                    it['stimmen'] = {'ja': st['ja'], 'nein': st['nein'], 'enthaltung': st['enthaltung']}
                if st.get('geheim'):
                    it['geheim'] = True
                    it['entscheidung'] = ''
                if re.search(r'ne pas rendre publi', e):
                    it['nicht_oeffentlich'] = True
                    it['entscheidung'] = ''
                if st['einstimmig'] and not it.get('parteien'):
                    it['entscheidung'] = ''  # Standardtext, spart Platz
                if it['ergebnis'] is None:
                    it['entscheidung'] = ''
            it['themen'] = themen_fuer(it['titel'], themen)
            punkte.append(it)
        s['punkte'] = punkte
    sitzungen.sort(key=lambda s: s['datum'])
    return sitzungen


def sanem_schreiben(stamm, heute, jahre, w):
    import gemeinden_sanem as S
    if not w:
        w = json.loads((OUT / 'wahlen2023.json').read_text())
    wahl = next((g for g in w.get('gemeinden', w) if g['slug'] == 'sanem'), None)
    mg, exe, sitz = S.sanem(get, txt, partei_id, wahl, themen_fuer, ohne_privatnamen, PERSONAL, stamm['themen'], jahre, UA)
    if not sitz:
        raise RuntimeError('keine Sitzungen gelesen')
    (OUT / 'sanem.json').write_text(json.dumps({
        'stand': heute, 'gemeinde': 'Sanem', 'slug': 'sanem',
        'quelle': S.BASIS + '/fr/seance-year/' + str(jahre[-1]) + '/',
        'quelle_rat': S.RAT,
        'schoeffenrat_parteien': exe,
        'mitglieder': [{'name': x[1], 'partei': x[2], 'rolle': x[3]} for x in mg],
        'annahmen': [
            'Grundlage ist das "Procès-verbal des votes" je Sitzung (PDF der Gemeinde). Es nennt bei nicht einstimmigen Punkten jedes Ratsmitglied mit Ja, Nein oder Enthaltung.',
            'Parteizugehörigkeit: aktuelle Mitglieder laut Seite "Le conseil communal", ausgeschiedene laut Wahlergebnis 2023 (Feld mitglieder).',
            'Haltung je Partei = Mehrheit ihrer Mitglieder; stimmen Mitglieder einer Partei unterschiedlich, steht die Partei unter "gespalten".',
            'Einstimmige Beschlüsse tragen keine Namensliste: alle anwesenden Parteien gelten als Ja.',
            'Erfasst ab Juli 2023 (Amtszeit des 2023 gewählten Gemeinderats).',
            'Personalentscheidungen und nicht öffentliche Punkte werden nicht ausgewertet; Namen von Privatpersonen in Titeln sind ersetzt.',
            'Text aus PDF maschinell gelesen; Punkte mit Feld "pruefen" haben eine Abweichung zwischen Stimmenzahl und erkannten Namen.'],
        'sitzungen': sitz}, ensure_ascii=False, separators=(',', ':')))
    n = sum(len(x['punkte']) for x in sitz)
    k = sum(1 for x in sitz for p in x['punkte'] if p.get('parteien'))
    f = sum(1 for x in sitz for p in x['punkte'] if p.get('pruefen'))
    print('Sanem:', len(sitz), 'Sitzungen,', n, 'Punkte,', k, 'mit Namensliste,', f, 'zu prüfen; Schöffenrat:', exe)


def nachbearbeiten(punkte, themen, ratsmitglieder=()):
    """Gemeinsam für PDF-Quellen: Privatnamen ersetzen, Personalien nicht auswerten, Themen zuordnen."""
    for p in punkte:
        p['titel'] = ohne_privatnamen(p['titel'], ratsmitglieder)
        e = p.get('entscheidung') or ''
        if (p.get('rubrik') and re.search(r'personnel', p['rubrik'], re.I)) or PERSONAL.search(p['titel']) \
                or re.search(r'(M\.|Mme|Madame|Monsieur)\s+[^:]{2,40}:\s*\d+\s*voix', e) or re.search(r'\d\d\.\d\d\.(19|20)\d\d$', p['titel']):
            p.update(personal=True, themen=[], entscheidung='')
            for k in ('parteien', 'parteien_genannt', 'gespalten', 'stimmen_partei'):
                p.pop(k, None)
            continue
        p['entscheidung'] = ohne_privatnamen(e, ratsmitglieder)
        p['themen'] = themen_fuer(p['titel'], themen)


def kayl_schreiben(stamm, heute, w):
    import gemeinden_blaetter as B, gemeinden_sanem as S
    if not w:
        w = json.loads((OUT / 'wahlen2023.json').read_text())
    wahl = next((g for g in w.get('gemeinden', w) if g['slug'] == 'kayl'), None)
    mg = B.kayl_mitglieder(get, txt, partei_id, wahl)
    print('Kayl: Ratsmitglieder', len(mg), file=sys.stderr)
    sitz = {}
    for url, titel in B.kayl_blaetter(get):
        try:
            t = S.pdf_text(url, UA)
        except Exception as e:  # noqa: BLE001
            print('Kayl: Blatt nicht lesbar', url, e, file=sys.stderr)
            continue
        for s in B.parse_blatt(t, mg, partei_id):
            if s['datum'] in sitz and len(sitz[s['datum']]['punkte']) >= len(s['punkte']):
                continue
            s['url'] = url
            s['blatt'] = titel
            s['video'] = None
            nachbearbeiten(s['punkte'], stamm['themen'], [x[1].split()[0].lower() for x in mg])
            sitz[s['datum']] = s
    if not sitz:
        raise RuntimeError('keine Sitzungen gelesen')
    sitzungen = [sitz[d] for d in sorted(sitz)]
    exe = sorted({x[2] for x in mg if x[3] in ('Bürgermeister', 'Schöffe')})
    (OUT / 'kayl.json').write_text(json.dumps({
        'stand': heute, 'gemeinde': 'Kayl', 'slug': 'kayl',
        'quelle': B.KAYL + '/bulletins-communaux/', 'quelle_rat': B.KAYL + '/conseil-communal/',
        'schoeffenrat_parteien': exe,
        'mitglieder': [{'name': x[1], 'partei': x[2], 'rolle': x[3]} for x in mg],
        'annahmen': [
            'Grundlage ist das "Bulletin communal" der Gemeinde (PDF, zweisprachig); gelesen wird der französische Teil. Das Blatt fasst die Beschlüsse zusammen, es ist kein Wortprotokoll.',
            'Bei nicht einstimmigen Beschlüssen nennt das Blatt meist Parteien oder Namen in Klammern. Genannte Parteien erhalten diese Haltung; nicht genannte anwesende Parteien zählen als Ja (bei abgelehnten Anträgen als Nein). Ohne genannte Parteien wird keine Haltung abgeleitet.',
            'Partei je Ratsmitglied laut Seite "Conseil communal" der Gemeinde, Ausgeschiedene laut Wahlergebnis 2023.',
            'Mehrere Abstimmungen zu einem Punkt (z. B. Antrag eines Ratsmitglieds, dann Hauptbeschluss) stehen als eigene Zeilen (Nummer mit /1, /2).',
            'Erfasst ab Juli 2023 (Amtszeit des 2023 gewählten Gemeinderats). Personalien, Wahlen von Personen und nicht öffentliche Punkte werden nicht ausgewertet.',
            'Spaltentext aus PDF maschinell zerlegt; einzelne Punkte können fehlen oder abgeschnitten sein.'],
        'sitzungen': sitzungen}, ensure_ascii=False, separators=(',', ':')))
    k = sum(1 for x in sitzungen for p in x['punkte'] if p.get('parteien'))
    print('Kayl:', len(sitzungen), 'Sitzungen,', sum(len(x['punkte']) for x in sitzungen), 'Punkte,', k, 'mit Parteihaltung; Schöffenrat:', exe)


def remich_schreiben(stamm, heute):
    import gemeinden_blaetter as B, gemeinden_sanem as S
    sitz = {}
    for url in B.remich_blaetter(get):
        try:
            t = S.pdf_text(url, UA, layout=False)
        except Exception as e:  # noqa: BLE001
            print('Remich: Blatt nicht lesbar', url, e, file=sys.stderr)
            continue
        for s in B.parse_buet(t, partei_id):
            if s['datum'] in sitz:
                continue
            s['url'] = url
            s['anwesend'] = []
            s['video'] = None
            nachbearbeiten(s['punkte'], stamm['themen'])
            sitz[s['datum']] = s
    if not sitz:
        raise RuntimeError('keine Sitzungen gelesen')
    sitzungen = [sitz[d] for d in sorted(sitz)]
    (OUT / 'remich.json').write_text(json.dumps({
        'stand': heute, 'gemeinde': 'Remich', 'slug': 'remich', 'ohne_parteien': True,
        'quelle': B.REMICH + '/de/publications/',
        'annahmen': [
            'Grundlage ist das Gemeindeblatt "De Buet" (PDF, zweisprachig). Es fasst die Beschlüsse jeder Sitzung zusammen.',
            'Das Blatt nennt bei nicht einstimmigen Beschlüssen nur die Zahl der Ja-, Nein- und Enthaltungsstimmen, nie wer wie gestimmt hat. Eine Haltung je Partei lässt sich daher nicht ablesen.',
            'Beschlüsse ohne Stimmenangabe gelten laut Blatt als einstimmig; sie werden hier nicht einzeln aufgeführt.',
            'Anfragen der Parteien: gezählt nach den Überschriften im Blatt ("1re question du parti …", "Questions introduites par le parti …").',
            'Erfasst ab Juli 2023. Personalien werden nicht ausgewertet. Text maschinell aus dem PDF gelesen; Titel können abgeschnitten sein.'],
        'sitzungen': sitzungen}, ensure_ascii=False, separators=(',', ':')))
    print('Remich:', len(sitzungen), 'Sitzungen,', sum(len(x['punkte']) for x in sitzungen), 'strittige Beschlüsse')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stamm = json.loads((ROOT / 'src/data/stammdaten.json').read_text())
    heute = datetime.date.today().isoformat()

    wf = OUT / 'wahlen2023.json'
    w = None
    if WAHLEN_NEU or not wf.exists():
        try:
            w = wahlen2023()
        except Exception as e:  # noqa: BLE001
            print('Wahlergebnisse nicht neu geladen, alte Datei bleibt:', e, file=sys.stderr)
    if w:
        wf.write_text(json.dumps({
            'stand': heute, 'quelle': f'{WAHL}/de/elections-communales/2023/resultats.html',
            'hinweis': 'Vorläufige amtliche Ergebnisse vom 11. Juni 2023. Nur Gemeinden mit Verhältniswahl, in denen eine Piraten-Liste antrat. Spätere Wechsel im Gemeinderat (Nachrücker, Parteiwechsel) sind hier nicht enthalten.',
            'gemeinden': w}, ensure_ascii=False, indent=0))
    else:
        print('Wahlergebnisse 2023 unverändert')

    jahre = list(range(2023, datetime.date.today().year + 1))
    if NUR in (None, 'sanem'):
        try:
            sanem_schreiben(stamm, heute, jahre, w)
        except Exception as e:  # noqa: BLE001
            print('Sanem nicht aktualisiert, alte Datei bleibt:', e, file=sys.stderr)
    if NUR in (None, 'kayl'):
        try:
            kayl_schreiben(stamm, heute, w)
        except Exception as e:  # noqa: BLE001
            print('Kayl nicht aktualisiert, alte Datei bleibt:', e, file=sys.stderr)
    if NUR in (None, 'remich'):
        try:
            remich_schreiben(stamm, heute)
        except Exception as e:  # noqa: BLE001
            print('Remich nicht aktualisiert, alte Datei bleibt:', e, file=sys.stderr)
    if NUR in (None, 'budget'):
        # Budgets nach den Sitzungsdaten, damit die Budget-Abstimmungen zugeordnet werden (Pétange folgt unten,
        # seine Abstimmungen kommen beim nächsten Lauf aus der dann aktuellen petange.json)
        try:
            import gemeinden_budget
            gemeinden_budget.OUT = OUT
            gemeinden_budget.main()
        except Exception as e:  # noqa: BLE001
            print('Budgets nicht aktualisiert, alte Datei bleibt:', e, file=sys.stderr)
    if NUR not in (None, 'petange'):
        return
    s = petange(stamm['themen'], jahre)
    letzte = next((x for x in reversed(s) if x['anwesend']), None)
    mehrheit = sorted({a['partei'] for a in (letzte or {}).get('anwesend', []) if a['rolle'] in ('Bürgermeister', 'Schöffe')})
    (OUT / 'petange.json').write_text(json.dumps({
        'stand': heute, 'gemeinde': 'Pétange', 'slug': 'petange',
        'quelle': 'https://petange.lu/administration/seances-du-conseil-communal/',
        'schoeffenrat_parteien': mehrheit,
        'annahmen': [
            'Einstimmige Beschlüsse tragen keine Parteiliste: alle in der Sitzung anwesenden Parteien gelten als Ja (Feld anwesend).',
            'Personalentscheidungen werden ohne Namen übernommen und nicht ausgewertet; Namen von Privatpersonen in Titeln (z. B. Grundstücksgeschäfte) sind durch [Privatperson] ersetzt.',
            'Haltung je Partei: Wenn der Bericht eine Partei bei Nein oder Enthaltung nennt, gilt das für sie; alle übrigen anwesenden Parteien werden als Ja gezählt (bei abgelehnten Anträgen umgekehrt).',
            'Schöffenrat und Gemeinderat werden aus der Anwesenheitsliste der jüngsten Sitzung abgeleitet.',
            'Themenzuordnung nach Stichworten im Titel des Tagesordnungspunkts (wie bei den Chamber-Abstimmungen, ergänzt um kommunale Begriffe).',
            'Geheime Abstimmungen (Personalien, Nominierungen) gehen nicht in die Parteiauswertung ein.'],
        'sitzungen': s}, ensure_ascii=False, separators=(',', ':')))
    n = sum(len(x['punkte']) for x in s)
    print('Pétange:', len(s), 'Sitzungen,', n, 'Punkte, Schöffenrat:', mehrheit)


if __name__ == '__main__':
    main()
