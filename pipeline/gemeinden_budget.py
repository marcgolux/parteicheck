"""Gemeindebudgets der Gemeinden mit Piraten-Vertretung (öffentliche PDFs der Gemeindeseiten).

Aufruf: python3 pipeline/gemeinden_budget.py [ausgabeordner]   (Standard: src/site/data/gemeinden)
Wird auch von gemeinden_import.py aufgerufen (wöchentlicher Lauf).

Quellen (es gibt keine Open Data zu Gemeindebudgets):
  Pétange, Kayl  vollständige Budgets (SIGI-Gescom, Fassung nach Genehmigung durch das Innenministerium),
                 gefunden über die Mediensuche der Gemeindeseiten (WordPress, /wp-json/wp/v2/media?search=budget).
                 Gelesen werden nur die Seiten "TABLEAU RÉCAPITULATIF": Einnahmen und Ausgaben je Funktion
                 (Plan budgétaire normalisé, Funktionen 0–9) und die Ergebniszeilen. Hat der Minister Beträge geändert,
                 gilt der Betrag des Ministers.
  Sanem          kein Budget-PDF; Eckzahlen aus der Budgetrede im Gemeindeheft "kuerz&knapp" (jeweils Nr. 1 des Jahres).
  Remich         kein Budget-PDF; Eckzahlen aus der Zusammenfassung "BUDGET INITIAL" im Gemeindeblatt "De Buet".
  Useldange      veröffentlicht keine Budgetzahlen (nur Meldung über die Abstimmung).
robots.txt: petange.lu, kayl.lu, useldeng.lu erlauben alles; suessem.lu und bierger.remich.lu haben keine (404).

Bereits gelesene PDFs werden nicht erneut geladen (Feld "gelesen" in budgets.json).
Die Abstimmung über das Budget kommt aus den schon vorhandenen Gemeinderatsdaten (petange.json, sanem.json, kayl.json, remich.json).
"""
import datetime, json, pathlib, re, subprocess, sys, tempfile, time, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
OUT = pathlib.Path(ARGS[0]) if ARGS else ROOT / 'src/site/data/gemeinden'
UA = 'parteicheck.lu-import/1.0 (+https://parteicheck.lu)'

FUNKTIONEN = {
    '0': 'Codes techniques', '1': 'Services généraux des administrations publiques', '2': 'Protection sociale',
    '3': 'Ordre et sécurité publics', '4': 'Affaires économiques', '5': "Protection de l'environnement",
    '6': 'Logements et équipements collectifs', '7': 'Santé', '8': 'Loisirs, culture et culte', '9': 'Enseignement'}

MEDIEN = {
    'petange': 'https://petange.lu/wp-json/wp/v2/media?search=budget&per_page=100&_fields=source_url,title',
    'kayl': 'https://www.kayl.lu/wp-json/wp/v2/media?search=budget&per_page=100&_fields=source_url,title',
}
SANEM_HEFTE = 'https://www.suessem.lu/fr/la-commune/publications/'
REMICH_HEFTE = 'https://bierger.remich.lu/de/publications/'
USELDANGE = 'https://useldeng.lu/la-commune/politique/les-seances-du-conseil-communal/'


def laden(url, timeout=180):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    time.sleep(2)
    return data


def pdf_text(url, layout=True):
    with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
        f.write(laden(url))
        f.flush()
        return subprocess.run(['pdftotext'] + (['-layout'] if layout else []) + [f.name, '-'],
                              capture_output=True, text=True, check=True).stdout


R_BETRAG = re.compile(r'-?\d{1,3}(?: \d{3})*,\d\d')


def zahl(s):
    return round(float(s.replace(' ', '').replace('.', '').replace(',', '.')), 2)


def grenzen(zs, kopf_re):
    """Spaltengrenzen einer Tabelle: [Beginn 2. Überschrift, Beginn "Montants fixés par le Ministre", Beginn 4. Überschrift].
    Beträge stehen rechtsbündig und ragen über ihre Überschrift hinaus; maßgeblich ist das Ende des Betrags."""
    kopf = next((z for z in zs if re.search(kopf_re, z)), None)
    fix = next((z.find('Montants fix') for z in zs if 'Montants fix' in z), -1)
    if not kopf or fix < 0:
        return None
    st = [m.start() for m in re.finditer(r'Recettes|D.penses|extraordinaire|ordinaire', kopf)]
    return [st[1], fix, st[3]] if len(st) == 4 else None


def zuordnen(zeile, gr):
    """Beträge einer Zeile den vier Spalten zuordnen (Gemeinderat 1/2, Minister 1/2)."""
    werte = [None] * 4
    for m in R_BETRAG.finditer(zeile):
        werte[sum(m.end() > g for g in gr)] = zahl(m.group())
    return werte


def endwert(v, m):
    """Betrag des Ministers, sonst der vom Gemeinderat beschlossene."""
    return m if m is not None else v


def sigi_lesen(text):
    """Liest die Seiten "TABLEAU RÉCAPITULATIF" eines SIGI-Gescom-Budgets.
    Ergebnis: {(art, jahr): {...}} mit art 'initial' oder 'rectifie'."""
    seiten = text.split('\f')
    res = {}
    for s in seiten:
        if 'TABLEAU R' not in s or 'CAPITULATIF' not in s:
            continue
        m = re.search(r'DU BUDGET (RECTIFI[ÉE] )?DE L.EXERCICE (\d{4})', s)
        if not m:
            continue
        key = ('rectifie' if m.group(1) else 'initial', int(m.group(2)))
        b = res.setdefault(key, {'art': key[0], 'jahr': key[1], 'ministre_geaendert': False})
        zs = s.split('\n')
        dienst = re.search(r'SERVICE (EXTRAORDINAIRE|ORDINAIRE)\s+Montants', s)
        if dienst:  # Seite je Funktion
            d = 'ordinaire' if dienst.group(1) == 'ORDINAIRE' else 'extraordinaire'
            pos = grenzen(zs, r'Recettes\s+D.penses\s+Recettes\s+D.penses')
            if not pos:
                continue
            x = b.setdefault(d, {'einnahmen': {}, 'ausgaben': {}})
            for z in zs:
                fm = re.match(r'\s*(\d)\s{2,}\S', z)
                tm = 'TOTAUX GENERAUX' in z
                if not fm and not tm:
                    continue
                v = zuordnen(z, pos)
                if v[2] is not None or v[3] is not None:
                    b['ministre_geaendert'] = True
                ein, aus = endwert(v[0], v[2]), endwert(v[1], v[3])
                if tm:
                    x['einnahmen_gesamt'], x['ausgaben_gesamt'] = ein, aus
                else:
                    f = fm.group(1)
                    if ein:
                        x['einnahmen'][f] = ein
                    if aus:
                        x['ausgaben'][f] = aus
        elif 'Total des recettes' in s:  # Ergebnisseite
            pos = grenzen(zs, r'ordinaire\s+extraordinaire\s+ordinaire\s+extraordinaire')
            if not pos:
                continue
            vorher = ''
            for z in zs:
                bez = re.match(r'\s*([A-Za-zÀ-ÿ][^\d]*?)\s{2,}', z + '  ')
                label = (bez.group(1).strip() if bez else z.strip())
                nur_zahlen = z.strip() and not re.sub(r'[\d ,.+-]', '', z).strip()
                if label.startswith('Total des d') and not R_BETRAG.search(z) and vorher:
                    z = vorher  # Beträge stehen hier manchmal eine Zeile über der Bezeichnung
                if nur_zahlen:
                    vorher = z
                    continue
                v = zuordnen(z, pos)
                if v[2] is not None or v[3] is not None:
                    b['ministre_geaendert'] = True
                eo, ee = endwert(v[0], v[2]), endwert(v[1], v[3])
                if label.startswith('Boni d') and 'finitif' in label:
                    b['boni_definitif'] = eo or 0
                elif label.startswith('Mali d') and 'finitif' in label and (eo or ee):
                    b['boni_definitif'] = -(eo or ee)
                elif label.startswith('Boni pr') and 'fin' in label and key[0] == 'rectifie':
                    b['boni_definitif'] = eo or 0
                elif label.startswith('Mali pr') and 'fin' in label and key[0] == 'rectifie' and (eo or ee):
                    b['boni_definitif'] = -(eo or ee)
                vorher = ''
    # nur vollständige Jahre
    out = {}
    for k, b in res.items():
        if all(d in b and 'ausgaben_gesamt' in b[d] for d in ('ordinaire', 'extraordinaire')):
            for d in ('ordinaire', 'extraordinaire'):
                x = b[d]
                summe = round(sum(x['ausgaben'].values()), 2)
                if abs(summe - x['ausgaben_gesamt']) > 1:
                    b.setdefault('pruefhinweise', []).append(f'Summe der Funktionen ({d}, Ausgaben) {summe} ≠ Total {x["ausgaben_gesamt"]}')
            out[k] = b
    # Gegenprobe: Ergebnis = Vorjahresergebnis (rectifié) + Einnahmen − Ausgaben
    for (art, j), b in out.items():
        v = out.get(('rectifie', j - 1))
        if art == 'initial' and v and 'boni_definitif' in b and 'boni_definitif' in v:
            soll = v['boni_definitif'] + sum(b[d]['einnahmen_gesamt'] - b[d]['ausgaben_gesamt'] for d in ('ordinaire', 'extraordinaire'))
            if abs(soll - b['boni_definitif']) > 1:
                b.setdefault('pruefhinweise', []).append(f'Ergebnis {b["boni_definitif"]} ≠ Vorjahr + Einnahmen − Ausgaben ({round(soll, 2)})')
    return out


# ------------------------------------------------------------------ Sanem
def sanem_hefte():
    h = laden(SANEM_HEFTE).decode('utf-8', 'replace')
    out = []
    for u in re.findall(r'href="(https://(?:www\.)?suessem\.lu/wp-content/uploads/[^"]*?kk_\d+_nr01-(\d\d)[^"]*\.pdf)"', h, re.I):
        if (u[0], 2000 + int(u[1])) not in out:
            out.append((u[0], 2000 + int(u[1])))
    return out


def eckzahlen_folge(text, labels):
    """Für jede Bezeichnung die Beträge (Format 1.234.567), die direkt darunter folgen."""
    zs = [z.strip() for z in text.split('\n') if z.strip()]
    res = {}
    for i, z in enumerate(zs):
        for key, lab in labels.items():
            if key in res or not re.fullmatch(lab, z, re.I):
                continue
            nums = []
            for y in zs[i + 1:i + 6]:
                m = re.fullmatch(r'(-?\d{1,3}(?:\.\d{3})+)(?:,\d+)?\s*€?', y)
                if not m:
                    break
                nums.append(int(m.group(1).replace('.', '')))
            if nums:
                res[key] = nums
    return res


def sanem_lesen(text, jahr):
    """Tabelle "Initial N-1 / Initial N" aus der Budgetrede (kuerz&knapp Nr. 1)."""
    kopf = re.search(rf'Initial\s*\n\s*{jahr - 1}\s*\n(?:\s*\n)*\s*Initial\s*\n\s*{jahr}', text)
    if not kopf:
        return None
    e = eckzahlen_folge(text[kopf.start():kopf.start() + 3000], {
        'oe': r'Recettes ordinaires', 'oa': r'D.penses ordinaires',
        'ee': r'Recettes extraordinaires', 'ea': r'D.penses extraordinaires', 'rn': r'R.sultat N'})
    if not all(k in e and len(e[k]) >= 2 for k in ('oe', 'oa', 'ee', 'ea')):
        return None
    b = {'art': 'initial', 'jahr': jahr,
         'ordinaire': {'einnahmen_gesamt': e['oe'][1], 'ausgaben_gesamt': e['oa'][1]},
         'extraordinaire': {'einnahmen_gesamt': e['ee'][1], 'ausgaben_gesamt': e['ea'][1]},
         'gerundet': True}
    if 'rn' in e and len(e['rn']) >= 2:
        b['boni_definitif'] = e['rn'][1]
    return b


# ------------------------------------------------------------------ Remich
def remich_hefte():
    h = laden(REMICH_HEFTE).decode('utf-8', 'replace')
    out = []
    for u in re.findall(r'href="(https?://bierger\.remich\.lu/wp-content/uploads/[^"]+\.pdf)"', h):
        u = u.replace('http://', 'https://')
        if 'buet' in u.lower() and re.search(r'/uploads/sites/\d+/(20(?:2[2-9]|[3-9]\d))/', u) and u not in out:
            out.append(u)
    return sorted(out)


def remich_lesen(text):
    i = text.find('BUDGET INITIAL')
    if i < 0:
        return None
    ab = text[max(0, i - 6000):i + 3000]
    jm = re.findall(r'(?:Haushaltsplan|BUDGET)\s+(20\d\d)', ab)
    if not jm:
        return None
    jahr = int(max(set(jm), key=jm.count))
    t = text[i:i + 3000]
    def zwei(lab):
        m = re.search(lab + r'[^\n]*\n\s*([\d.]+)\s*€\s*\n\s*([\d.]+)\s*€', t)
        return (int(m.group(1).replace('.', '')), int(m.group(2).replace('.', ''))) if m else None
    e, a = zwei(r'Total des recettes'), zwei(r'Total des d.penses')
    if not e or not a:
        return None
    return {'art': 'initial', 'jahr': jahr, 'gerundet': True,
            'ordinaire': {'einnahmen_gesamt': e[0], 'ausgaben_gesamt': a[0]},
            'extraordinaire': {'einnahmen_gesamt': e[1], 'ausgaben_gesamt': a[1]}}


# ------------------------------------------------------------------ Abstimmungen
def abstimmung(sitzungen, jahr):
    """Abstimmung über das Budget (initial) des Jahres im Gemeinderat, aus den vorhandenen Sitzungsdaten.
    Werden rectifié und initial unter demselben Titel nacheinander abgestimmt, gilt die zweite Abstimmung."""
    for s in sitzungen:
        kand = []
        for p in s.get('punkte', []):
            t = p.get('titel', '')
            tl = t.lower()
            if not re.search(r'\b(vote|votes|approbation)\b', tl) or 'budget' not in tl or str(jahr) not in t:
                continue
            if re.search(r'office|asbl|modification|cr[ée]dit|articles|pr[ée]visionnel|epicerie|participatif', tl):
                continue
            if re.search(rf'rectifi[ée]e?\s+(?:de l.exercice\s+)?{jahr}', tl):
                continue
            if re.search(r'rectifi[ée]e?\s+(?:de l.exercice\s+)?\d{4}\s*:\s*$', tl):
                continue  # Teilpunkt "Budget rectifié 2025 :"
            if p.get('parteien') or p.get('stimmen') or p.get('einstimmig'):
                kand.append(p)
        if kand:
            p = kand[-1]
            return {'datum': s['datum'], 'titel': p['titel'], 'url': s.get('url'), 'parteien': p.get('parteien'),
                    'stimmen': p.get('stimmen'), 'einstimmig': bool(p.get('einstimmig'))}
    return None


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    datei = OUT / 'budgets.json'
    alt = json.loads(datei.read_text()) if datei.exists() else {}
    gelesen = alt.get('gelesen', {})          # url -> Liste gefundener (art, jahr) oder []
    daten = {g: {} for g in ('petange', 'kayl', 'sanem', 'remich')}
    for g in daten:
        for j in alt.get('gemeinden', {}).get(g, {}).get('jahre', []):
            if not j.get('ohne_zahlen'):
                daten[g][(j['art'], str(j['jahr']))] = {k: v for k, v in j.items() if k != 'abstimmung'}

    def merken(g, url, b):
        k = (b['art'], str(b['jahr']))
        b['quelle'] = url
        # neuere Fassung (z. B. rectifié aus dem Folgejahr) ersetzt nicht das Budget aus dem eigenen Jahres-PDF
        if k not in daten[g] or daten[g][k].get('quelle') == url or b['art'] == 'rectifie':
            daten[g][k] = b

    # Pétange, Kayl: vollständige Budgets
    for g, api in MEDIEN.items():
        try:
            medien = json.loads(laden(api))
        except Exception as e:  # noqa: BLE001
            print(g, 'Mediensuche fehlgeschlagen:', e, file=sys.stderr)
            continue
        for m in medien:
            u, titel = m.get('source_url', ''), (m.get('title') or {}).get('rendered', '')
            if not u.lower().endswith('.pdf') or not re.match(r'Budget[ _]\d{4}\b', titel) or re.search(r'pr[ée]sentation', titel + u, re.I):
                continue
            if u in gelesen:
                continue
            try:
                r = sigi_lesen(pdf_text(u))
            except Exception as e:  # noqa: BLE001
                print(g, 'nicht gelesen:', u, e, file=sys.stderr)
                continue
            gelesen[u] = sorted(f'{a}:{j}' for a, j in r)
            for b in r.values():
                merken(g, u, b)
            print(g, titel, '->', gelesen[u] or 'keine Tabelle gefunden (Scan?)')

    # Sanem
    try:
        for u, jahr in sanem_hefte():
            if u in gelesen or jahr < 2018:
                continue
            try:
                b = sanem_lesen(pdf_text(u, layout=False), jahr)
            except Exception as e:  # noqa: BLE001
                print('sanem nicht gelesen:', u, e, file=sys.stderr)
                continue
            gelesen[u] = [f'initial:{jahr}'] if b else []
            if b:
                merken('sanem', u, b)
            print('sanem', jahr, '->', 'ok' if b else 'keine Eckzahlen')
    except Exception as e:  # noqa: BLE001
        print('Sanem-Hefte nicht geladen:', e, file=sys.stderr)

    # Remich
    try:
        for u in remich_hefte():
            if u in gelesen:
                continue
            try:
                b = remich_lesen(pdf_text(u, layout=False))
            except Exception as e:  # noqa: BLE001
                print('remich nicht gelesen:', u, e, file=sys.stderr)
                continue
            gelesen[u] = [f'initial:{b["jahr"]}'] if b else []
            if b:
                merken('remich', u, b)
            print('remich', u.rsplit('/', 1)[-1], '->', b['jahr'] if b else '-')
    except Exception as e:  # noqa: BLE001
        print('Remich-Hefte nicht geladen:', e, file=sys.stderr)

    # Ausgabe: je Gemeinde Jahre absteigend, mit Abstimmung
    gem = {}
    for g, d in daten.items():
        try:
            sitz = json.loads((OUT / f'{g}.json').read_text()).get('sitzungen', [])
        except Exception:  # noqa: BLE001
            sitz = []
        jahre = []
        for (art, j), b in d.items():
            x = dict(b)
            if art == 'initial':
                x['abstimmung'] = abstimmung(sitz, int(j))
            jahre.append(x)
        # schon abgestimmt, Zahlen noch nicht veröffentlicht
        for j in range(2024, datetime.date.today().year + 2):
            if ('initial', str(j)) not in d:
                a = abstimmung(sitz, j)
                if a:
                    jahre.append({'art': 'initial', 'jahr': j, 'abstimmung': a, 'ohne_zahlen': True})
        jahre.sort(key=lambda x: (-x['jahr'], x['art']))
        gem[g] = {'jahre': jahre}
    gem['petange']['quelle'] = 'https://petange.lu/'
    gem['kayl']['quelle'] = 'https://www.kayl.lu/'
    gem['sanem']['quelle'] = SANEM_HEFTE
    gem['remich']['quelle'] = REMICH_HEFTE
    gem['petange']['art'] = gem['kayl']['art'] = 'vollstaendig'
    gem['sanem']['art'] = gem['remich']['art'] = 'eckzahlen'
    gem['useldange'] = {'art': 'keine', 'quelle': USELDANGE, 'jahre': []}

    datei.write_text(json.dumps({
        'stand': datetime.date.today().isoformat(),
        'funktionen': FUNKTIONEN,
        'annahmen': [
            'Keine Gemeinde veröffentlicht ihr Budget als Open Data. Gelesen werden die PDFs auf den offiziellen Gemeindeseiten.',
            'Pétange und Kayl: vollständige Budgets in der vom Innenminister genehmigten Fassung; hat der Minister Beträge geändert, gilt sein Betrag.',
            'Sanem und Remich veröffentlichen kein Budget-PDF; die Eckzahlen stammen aus den Gemeindeheften (Sanem: Budgetrede in „kuerz&knapp“, Remich: Zusammenfassung in „De Buet“) und sind dort auf ganze Euro gerundet.',
            'Useldange veröffentlicht keine Budgetzahlen.',
            'Gliederung nach Funktionen des einheitlichen Budgetplans der Gemeinden (0–9).',
            'Budget = Plan, nicht die tatsächlichen Ausgaben (die stehen erst im Compte administratif).'],
        'gelesen': gelesen,
        'gemeinden': gem}, ensure_ascii=False, separators=(',', ':')))
    print('Budgets:', {g: len(v['jahre']) for g, v in gem.items()})


if __name__ == '__main__':
    main()
