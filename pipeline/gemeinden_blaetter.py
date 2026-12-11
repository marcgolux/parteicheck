"""Gemeinderatsbeschlüsse aus Gemeindeblättern (PDF, zweispaltig): Kayl ("Bulletin communal") und Remich ("De Buet").

Die Blätter fassen jede Sitzung zusammen: Tagesordnungspunkt, kurze Beschreibung, Abstimmung
("→ VOTE UNANIME." oder "→ VOTE : 10 voix pour (CSV, LSAP), 3 voix contre (DP, …)").
Text mit pdftotext -layout, Spalten je Seite getrennt. Nur der französische Teil wird gelesen.
"""
import re, unicodedata

MONATE = {m: i + 1 for i, m in enumerate(['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août',
                                          'septembre', 'octobre', 'novembre', 'décembre'])}
MONATE.update({'fevrier': 2, 'aout': 8, 'decembre': 12})
DATUM_RE = re.compile(r'(\d{1,2})(?:er)?\s+(' + '|'.join(MONATE) + r')\s+(20\d\d)', re.I)


def norm(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z]+', ' ', s).strip()


def entspalten(text, lo=40, hi=95):
    """Zweispaltige Seiten aus pdftotext -layout in eine Spalte nach der anderen umbauen."""
    out = []
    for seite in text.split('\f'):
        zs = seite.split('\n')
        if sum(1 for z in zs if len(z.rstrip()) > hi - 10) < 5:
            out.extend(zs)
            continue
        sc = {c: sum(1 for z in zs if len(z) > c and z[c - 1:c + 1] != '  ') for c in range(lo, hi)}
        best = min(sc, key=lambda c: (sc[c], abs(c - 68)))
        rechts = [z[best:].rstrip() for z in zs]
        ind = min((len(r) - len(r.lstrip()) for r in rechts if r.strip()), default=0)
        out.extend(z[:best].rstrip() for z in zs)
        out.append('')
        out.extend(r[ind:] for r in rechts)
    return '\n'.join(out)


def datum(s):
    m = DATUM_RE.search(s)
    if m:
        return f'{m.group(3)}-{MONATE[m.group(2).lower()]:02d}-{int(m.group(1)):02d}'
    m = re.search(r'(\d\d)\.(\d\d)\.(20\d\d)', s)
    return f'{m.group(3)}-{m.group(2)}-{m.group(1)}' if m else None


ITEM = re.compile(r'^\s{0,4}(\d{1,2}(?:\.\d{1,2}){0,2})\.?\s+([A-ZÀ-Ý«"].{3,})$')
ZAHL = re.compile(r'(\d+|une?)\s+(?:voix|votes?|stimmen?)?\s*(pour|en faveur|contre|abstentions?|bulletins? (?:blancs?|non[- ]valables?|nuls?))\s*(?:\(([^)]*)\))?', re.I)


def stimmen_lesen(t, partei_von):
    """'VOTE : 10 voix pour (CSV, LSAP), 3 voix contre (DP, Piraten)' -> Zahlen + Parteien je Haltung."""
    r = {'ja': 0, 'nein': 0, 'enthaltung': 0, 'parteien': {}, 'pruefen': False}
    for m in ZAHL.finditer(t):
        n = 1 if m.group(1).lower() in ('un', 'une') else int(m.group(1))
        art = m.group(2).lower()
        k = 'ja' if art in ('pour', 'en faveur') else 'nein' if art == 'contre' else 'enthaltung'
        r[k] += n
        if m.group(3):
            for teil in re.split(r',|\bet\b|/', m.group(3)):
                for pid in partei_von(teil):
                    r['parteien'].setdefault(pid, {'ja': 0, 'nein': 0, 'enthaltung': 0})[k] += 1
    return r


def parse_blatt(text, mitglieder, partei_id, start='2023-07-01'):
    """-> [{datum, anwesend, punkte}] aus einem Gemeindeblatt."""
    zs = entspalten(text).split('\n')

    def partei_von(teil):
        p = partei_id(teil)
        if p:
            return [p]
        t = ' ' + norm(teil) + ' '
        return [x[2] for x in mitglieder if f' {x[0]} ' in t][:1]

    sitzungen, s, it, modus, huis, rub, rubname = [], None, None, None, False, None, None
    i = 0
    while i < len(zs):
        z = zs[i]
        st = z.strip()
        i += 1
        if re.match(r'Séance publique', st):
            d = datum(st) or datum(' '.join(zs[max(0, i - 6):i - 1]))
            if d and 'EXTRAIT' not in ' '.join(zs[max(0, i - 6):i]):
                s = {'datum': d, '_anw': '', 'punkte': {}, 'reihe': []}
                sitzungen.append(s)
                it, modus, huis, rub, rubname = None, 'kopf', False, None, None
            continue
        if s is None:
            continue
        if re.match(r'(Gemeinderatssitzung|Öffentliche Sitzung|EXTRAIT DU REGISTRE)', st):
            s, it = None, None
            continue
        if modus == 'kopf':
            if st.startswith('Présents'):
                modus = 'anw'
            continue
        if modus == 'anw':
            if re.match(r'Absents?|ORDRE DU JOUR', st):
                modus = 'absent' if st.startswith('Absent') else 'odj'
            else:
                s['_anw'] += ' ' + st
            continue
        if modus == 'absent':
            if re.match(r'b\)', st) or not st:
                s['_abs'] = s.get('_abs', '') + ' ' + st
                if re.match(r'b\)', st):
                    modus = 'odj'
            else:
                s['_abs'] = s.get('_abs', '') + ' ' + st
            continue
        if re.search(r'huis clos', st, re.I):
            huis = True
            continue
        m = ITEM.match(z)
        if m and not st.startswith('→'):
            nr, titel = m.group(1), m.group(2).strip()
            buchst = re.sub(r'[^A-Za-zÀ-ÿ]', '', titel)
            if '.' not in nr and buchst and sum(c.isupper() for c in buchst) > 0.8 * len(buchst):
                rub, rubname = nr, titel.capitalize()  # Rubrik in Großbuchstaben ("2. POLITIQUE")
                titel = rubname
            elif '.' not in nr and rub:
                nr = rub + '.' + nr  # ältere Blätter zählen je Rubrik neu ("1. Création …")
            while i < len(zs) and zs[i].strip() and not zs[i].strip().startswith('→') and not ITEM.match(zs[i]) \
                    and (titel.endswith(('–', '-', ',', 'de', 'du', 'des', 'la', 'le', 'et', 'à')) or zs[i].strip()[:1].islower()) and len(titel) < 300:
                titel += ' ' + zs[i].strip()
                i += 1
            titel = re.sub(r'\s+', ' ', titel.replace('- ', '-' if False else '- '))
            if nr not in s['punkte']:
                s['punkte'][nr] = {'nr': nr, 'rubrik': rubname if nr.split('.')[0] == rub else None, 'titel': titel,
                                   'entscheidung': '', 'ergebnis': None, 'einstimmig': False}
                s['reihe'].append(nr)
            it = s['punkte'][nr]
            if '.' not in nr:
                it['rubrik_kopf'] = True
            if huis:
                it['nicht_oeffentlich'] = True
            continue
        if st.startswith('•') and it is not None:
            b = st.lstrip('• ')
            while i < len(zs) and zs[i].strip() and not re.match(r'\s*[→•]', zs[i]) and not ITEM.match(zs[i]) and len(b) < 300:
                b += ' ' + zs[i].strip()
                i += 1
            it['_bullet'] = re.sub(r'-\s+(?=[a-zé])', '', b)
            continue
        if st.startswith('→') and it is not None:
            v = st
            while i < len(zs) and zs[i].strip() and not re.match(r'\s*[→•]', zs[i]) and not ITEM.match(zs[i]) \
                    and (re.search(r'^\s*\d+ (voix|votes?|abst)|^\s*\(|[A-Za-zé]-$|,$|\($|:$', zs[i] + '|' + v) or not re.search(r'[.)]\s*$', v)) and len(v) < 500:
                v += ' ' + zs[i].strip()
                i += 1
            v = re.sub(r'-\s+(?=[a-zé])', '', v)
            it.setdefault('_votes', []).append((v, it.pop('_bullet', None)))
    out = []
    for s in sitzungen:
        if s['datum'] < start or not s['reihe']:
            continue
        anw_txt = s['_anw']
        anwesend = []
        for x in mitglieder:
            if re.search(r'(?<![a-z])' + re.escape(x[0]) + r'(?![a-z])', norm(anw_txt)):
                anwesend.append({'name': x[1], 'partei': x[2], 'rolle': x[3] if x[3] != 'ausgeschieden' else 'Gemeinderat'})
        punkte = []
        for nr in s['reihe']:
            basis = s['punkte'][nr]
            votes = basis.pop('_votes', [])
            basis.pop('_bullet', None)
            if basis.pop('rubrik_kopf', False) and not votes:
                continue
            if not votes:
                punkte.append(basis)
                continue
            for k, (v, bullet) in enumerate(votes):
                p = dict(basis)
                if len(votes) > 1:
                    p['nr'] = f"{nr}/{k + 1}"
                    if bullet:
                        p['titel'] = f"{basis['titel']}: {bullet[:250]}"
                elif bullet and re.match(r'Points port', basis['titel']):
                    p['titel'] = f"{basis['titel']}: {bullet[:250]}"
                bewerte(p, v, anwesend, partei_von)
                punkte.append(p)
        out.append({'datum': s['datum'], 'anwesend': anwesend, 'punkte': punkte})
    return out


def bewerte(p, v, anwesend, partei_von):
    if True:
        if v:
                p['entscheidung'] = re.sub(r'^→\s*', '', v)
                if re.search(r'unanim|einstimmig', v, re.I):
                    p.update(ergebnis='angenommen', einstimmig=True, entscheidung='')
                elif re.search(r'secret', v, re.I):
                    p.update(geheim=True, entscheidung='')
                else:
                    r = stimmen_lesen(v, partei_von)
                    if r['ja'] or r['nein'] or r['enthaltung']:
                        p['stimmen'] = {k: r[k] for k in ('ja', 'nein', 'enthaltung')}
                        p['ergebnis'] = 'angenommen' if r['ja'] > r['nein'] else 'abgelehnt'
                        present = sorted({a['partei'] for a in anwesend})
                        genannt = {pid: max(c, key=c.get) for pid, c in r['parteien'].items()}
                        rest = 'ja' if p['ergebnis'] == 'angenommen' else 'nein'
                        pos = {pid: genannt.get(pid, rest) for pid in present}
                        pos.update(genannt)
                        if not genannt:
                            pass  # keine Parteien genannt: nur Stimmenzahl, keine Haltung ableiten
                        elif any(h != 'ja' for h in pos.values()) or p['ergebnis'] == 'abgelehnt':
                            p['parteien'] = pos
                            p['parteien_genannt'] = sorted(genannt)
                        else:
                            p['einstimmig'] = True
                        if r['ja'] == r['nein']:
                            p['ergebnis'] = 'Stimmengleichheit'


# ---------------------------------------------------------------- Kayl
KAYL = 'https://www.kayl.lu'


def kayl_mitglieder(get, txt, partei_id, wahl):
    h = get(KAYL + '/conseil-communal/')
    m = []
    teile = re.split(r'<a[^>]+href="https://www\.kayl\.lu/team/[^"]*"[^>]*>', h)[1:]
    for t in teile:
        name = txt(t.split('</a>')[0])
        rest = txt(t.split('</a>', 1)[1][:600]) if '</a>' in t else ''
        pid = partei_id(rest[:60])
        if not name or not pid:
            continue
        vor, nach = name.split(' ', 1) if ' ' in name else ('', name)
        rolle = 'Bürgermeister' if re.search(r'bourgmestre', rest[:40], re.I) else 'Schöffe' if re.search(r'[ée]chevin', rest[:40], re.I) else 'Gemeinderat'
        nn = norm(nach)
        if nn and all(x[0] != nn for x in m):
            m.append((nn, f'{nach.title()} {vor}'.strip(), pid, rolle))
    bekannt = {x[0] for x in m}
    for liste in (wahl or {}).get('listen', []):
        for g in liste.get('gewaehlt', []):
            nach = ' '.join(t for t in g.split() if t.isupper() and len(t) > 1)
            n = norm(nach.split('-')[-1]) if nach else ''
            vor = next((t for t in g.split() if not t.isupper()), '')
            if n and not any(n == b or n in b.split() for b in bekannt):
                m.append((n, f'{nach.title()} {vor}'.strip(), liste['partei'], 'ausgeschieden'))
    return m


def kayl_blaetter(get):
    h = get(KAYL + '/bulletins-communaux/')
    out = []
    for href, titel in re.findall(r'<a[^>]+href="(https://www\.kayl\.lu/[^"]+)"[^>]*>\s*(Bulletin communal[^<]*)</a>', h):
        m = re.search(r'(\d\d)/(\d\d)', titel)
        if m and (href, titel) not in out:
            out.append((href, titel.strip()))
    return out
