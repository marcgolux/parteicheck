"""Gemeinderat Sanem (Suessem): "Procès-verbal des votes" je Sitzung (PDF, suessem.lu).

Die PVs nennen bei strittigen Punkten jedes Ratsmitglied mit Ja, Nein oder Enthaltung.
Die Partei jedes Mitglieds kommt von der Seite "Le conseil communal" (aktuelle Mitglieder)
und aus den Wahlergebnissen 2023 (ausgeschiedene Mitglieder).

Braucht pdftotext (poppler-utils). robots.txt von suessem.lu: nicht vorhanden (404), also keine Sperre.
"""
import os, re, subprocess, sys, tempfile, time, urllib.request, unicodedata

BASIS = 'https://www.suessem.lu'
RAT = BASIS + '/fr/la-commune/la-vie-politique/le-conseil-communal/'
START = '2023-07-01'  # Amtszeit des 2023 gewählten Gemeinderats (Einsetzung Juli 2023)


def norm(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z]+', ' ', s).strip()


def pdf_text(url, ua):
    req = urllib.request.Request(url, headers={'User-Agent': ua})
    with urllib.request.urlopen(req, timeout=90) as r, tempfile.NamedTemporaryFile(suffix='.pdf') as f:
        f.write(r.read())
        f.flush()
        out = subprocess.run(['pdftotext', '-layout', f.name, '-'], capture_output=True, text=True, check=True).stdout
    time.sleep(2)
    return out


def mitglieder(get, txt, partei_id, wahl):
    """[(nachname_norm, anzeige, partei, rolle)] aus der Ratsseite + Gewählte 2023."""
    h = get(RAT)
    i = h.find('Le conseil communal</h1>')
    zeilen = [z for z in (txt(x) for x in re.split(r'<(?:div|h\d|p|span|br)[^>]*>', h[i if i > 0 else 0:])) if z]
    m, rolle = [], None
    for k, z in enumerate(zeilen):
        if re.fullmatch(r'(Bourgmestre|Échevine?|Conseill(?:er|ère))', z):
            rolle = z
            continue
        if rolle and k + 1 < len(zeilen) and partei_id(z) and not partei_id(zeilen[k + 1]):
            name = zeilen[k + 1]
            vor, _, nach = name.partition(' ')
            r = 'Bürgermeister' if rolle.startswith('Bourg') else 'Schöffe' if rolle.startswith('Éch') else 'Gemeinderat'
            m.append((norm(nach), f'{nach} {vor}', partei_id(z), r))
            rolle = None
    bekannt = {x[0] for x in m}
    for liste in (wahl or {}).get('listen', []):
        for g in liste.get('gewaehlt', []):
            nach = ' '.join(t for t in g.split() if t.isupper() and len(t) > 1 and t not in ('VVE', 'EP'))
            nach = nach.split(' VVE')[0]
            n = norm(nach.split()[0]) if nach else ''
            if n and not any(n in b.split() or b.startswith(n) for b in bekannt):
                vor = ' '.join(t for t in g.split() if not t.isupper())
                m.append((n, f'{nach.title()} {vor}'.strip(), liste['partei'], 'ausgeschieden'))
    return m


def sitzungsliste(get, jahre):
    out = []
    for j in jahre:
        try:
            h = get(f'{BASIS}/fr/seance-year/{j}/')
        except Exception as e:  # noqa: BLE001
            print('Sanem: Jahresseite fehlt', j, e, file=sys.stderr)
            continue
        for li in re.findall(r'<li>\s*<div class="seance-date">(.*?)</li>', h, re.S):
            d = re.match(r'\s*(\d\d)\.(\d\d)', li)
            pdf = re.search(r'href="([^"]+\.pdf)"', li)
            audio = re.search(r'href="([^"]+)"[^>]*>\s*Version Audio', li)
            if d and pdf:
                datum = f'{j}-{d.group(2)}-{d.group(1)}'
                if datum >= START:
                    out.append({'datum': datum, 'url': pdf.group(1),
                                'audio': audio.group(1).split('?')[0] if audio else None})
    return sorted(out, key=lambda s: s['datum'])


def finde(text, mg):
    """Ratsmitglieder, deren Nachname im Text vorkommt."""
    t = ' ' + norm(text) + ' '
    return [x for x in mg if f' {x[0]} ' in t]


ITEM = re.compile(r'^\s{2,}(\d{1,3})\.\s*(?:([a-z])\.\s*)?(\S.*)$')
SUB = re.compile(r'^\s{6,}([a-z])\.\s+(\S.*)$')
KOPF = re.compile(r'Vote\(s\) positif|Vote\(s\) n[ée]gatif|Abstention')


def spalten(kopf, block):
    """Namensblock unter der Kopfzeile nach Spaltenposition aufteilen."""
    starts = [(m.start(), k) for m, k in ((re.search(p, kopf), k) for p, k in
              ((r'Vote\(s\) positif', 'ja'), (r'Vote\(s\) n[ée]gatif', 'nein'), (r'Abstention', 'enthaltung'))) if m]
    zahlen = {}
    for p, k in ((r'positif\(s\)\s*:\s*(\d*)', 'ja'), (r'n[ée]gatif\(s\)\s*:\s*(\d*)', 'nein'), (r'Abstention\(s\)\s*:\s*(\d*)', 'enthaltung')):
        m = re.search(p, kopf)
        if m:
            zahlen[k] = int(m.group(1) or 0)
    teile = {k: [] for _, k in starts}
    for z in block:
        for w in re.finditer(r'\S+', z):
            k = starts[0][1]
            for pos, kk in starts:
                if w.start() + 3 >= pos:
                    k = kk
            teile[k].append(w.group(0))
    return zahlen, {k: ' '.join(v) for k, v in teile.items()}


def naechste_ist_punkt(zeilen, j):
    while j < len(zeilen) and (not zeilen[j].strip() or zeilen[j].strip().isdigit()):
        j += 1
    return j < len(zeilen) and bool(ITEM.match(zeilen[j]))


def parse_pv(text, mg):
    zeilen = text.split('\n')
    anw_txt, i = '', 0
    while i < len(zeilen) and not zeilen[i].startswith('Présents'):
        i += 1
    while i < len(zeilen) and not re.search(r'secr[ée]taire|Absent', zeilen[i]):
        anw_txt += ' ' + zeilen[i]
        i += 1
    anwesend = [{'name': x[1], 'partei': x[2], 'rolle': x[3] if x[3] != 'ausgeschieden' else 'Gemeinderat'}
                for x in finde(anw_txt, mg)]
    punkte, it, rubrik, aktiv, huis, letzte = [], None, None, False, False, 0
    eltern = buchst = None
    j = i
    while j < len(zeilen):
        z = zeilen[j]
        s = z.strip()
        j += 1
        if not s or re.match(r'Page \d+ sur \d+', s):
            continue
        if re.match(r'S[ée]ance (?:à huis clos|publique)', s):
            aktiv, huis, rubrik = True, 'huis clos' in s, None
            continue
        if not aktiv:
            continue
        m = ITEM.match(z)
        if m and (int(m.group(1)) > letzte or (int(m.group(1)) == letzte and m.group(2))) and int(m.group(1)) <= letzte + 3:
            letzte = int(m.group(1))
            titel = m.group(3).strip()
            while j < len(zeilen) and zeilen[j].startswith('      ') and zeilen[j].strip() and not KOPF.search(zeilen[j]) \
                    and not ITEM.match(zeilen[j]) and not SUB.match(zeilen[j]) and len(titel) < 400:
                titel += ' ' + zeilen[j].strip()
                j += 1
            it = {'nr': m.group(1) + (m.group(2) or ''), 'rubrik': rubrik, 'titel': re.sub(r'\s+', ' ', titel),
                  'entscheidung': '', 'ergebnis': None, 'einstimmig': False}
            if huis:
                it['nicht_oeffentlich'] = True
            punkte.append(it)
            eltern, buchst = (dict(it), '`') if not m.group(2) and titel.rstrip().endswith(':') else (None, None)
            continue
        m = SUB.match(z)
        if m and it is not None and eltern is not None and m.group(1) == chr(ord(buchst) + 1):
            buchst = m.group(1)
            titel = m.group(2).strip()
            while j < len(zeilen) and zeilen[j].startswith('      ') and zeilen[j].strip() and not KOPF.search(zeilen[j]) \
                    and not SUB.match(zeilen[j]) and not ITEM.match(zeilen[j]) and len(titel) < 400:
                titel += ' ' + zeilen[j].strip()
                j += 1
            kopf = re.sub(r'\s*:\s*$', '', eltern['titel'])
            it = dict(eltern, nr=eltern['nr'] + buchst, titel=re.sub(r'\s+', ' ', f'{kopf}: {titel}'))
            if eltern in punkte:
                punkte.remove(eltern)
            punkte.append(it)
            continue
        if it is not None and re.match(r'Vote unanime', s):
            it.update(ergebnis='angenommen', einstimmig=True)
            continue
        if it is not None and KOPF.search(s) and 'positif' in s:
            blk = []
            while j < len(zeilen) and zeilen[j].strip() and not ITEM.match(zeilen[j]) and not re.match(r'\s*Page \d', zeilen[j]):
                blk.append(zeilen[j])
                j += 1
            zahlen, teile = spalten(z, blk)
            namen = {k: finde(v, mg) for k, v in teile.items()}
            st = {'ja': zahlen.get('ja', 0), 'nein': zahlen.get('nein', 0), 'enthaltung': zahlen.get('enthaltung', 0)}
            it['stimmen'] = st
            it['ergebnis'] = 'angenommen' if st['ja'] > st['nein'] else 'abgelehnt'
            pro = {}
            for k, xs in namen.items():
                for x in xs:
                    pro.setdefault(x[2], {'ja': 0, 'nein': 0, 'enthaltung': 0})[k] += 1
            it['parteien'] = {p: max(v, key=v.get) for p, v in pro.items()}
            it['parteien_genannt'] = sorted(pro)
            gespalten = sorted(p for p, v in pro.items() if sum(1 for n in v.values() if n) > 1)
            if gespalten:
                it['gespalten'] = gespalten
                it['stimmen_partei'] = {p: pro[p] for p in gespalten}
            if sum(len(v) for v in namen.values()) != sum(st.values()):
                it['pruefen'] = 'Namen und Stimmenzahl stimmen nicht überein'
            continue
        if it is not None and re.match(r'Est nomm|Sont nomm|Néant', s):
            continue
        if not z.startswith(' ') and len(s) < 60 and naechste_ist_punkt(zeilen, j):
            rubrik = s
    return anwesend, punkte


def sanem(get, txt, partei_id, wahl, themen_fuer, ohne_privatnamen, PERSONAL, themen, jahre, ua):
    mg = mitglieder(get, txt, partei_id, wahl)
    print('Sanem: Ratsmitglieder', len(mg), file=sys.stderr)
    sitz = []
    for s in sitzungsliste(get, jahre):
        try:
            t = pdf_text(s['url'], ua)
        except Exception as e:  # noqa: BLE001
            print('Sanem: PV nicht lesbar', s['url'], e, file=sys.stderr)
            continue
        if os.environ.get('SANEM_TXT'):  # nur zur Fehlersuche
            os.makedirs(os.environ['SANEM_TXT'], exist_ok=True)
            open(os.path.join(os.environ['SANEM_TXT'], s['datum'] + '.txt'), 'w').write(t)
        anw, punkte = parse_pv(t, mg)
        for p in punkte:
            p['titel'] = ohne_privatnamen(p['titel'])
            if (p.get('rubrik') and re.search(r'personnel', p['rubrik'], re.I)) or PERSONAL.search(p['titel']):
                p.update(personal=True, themen=[])
                for k in ('parteien', 'parteien_genannt', 'gespalten', 'stimmen_partei'):
                    p.pop(k, None)
                continue
            p['themen'] = themen_fuer(p['titel'], themen)
        sitz.append({'datum': s['datum'], 'url': s['url'], 'audio_sitzung': s['audio'], 'video': None,
                     'anwesend': anw, 'punkte': punkte})
    exec_ = sorted({x[2] for x in mg if x[3] in ('Bürgermeister', 'Schöffe')})
    return mg, exec_, sitz
