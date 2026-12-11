"""Gemeinderatsbeschlüsse aus Gemeindeblättern (PDF, zweispaltig): Kayl ("Bulletin communal").
(Remich "De Buet" nennt nur Stimmenzahlen, keine Parteien oder Namen: nicht ausgewertet, nur verlinkt.)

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
            titel = re.sub(r'\s+', ' ', titel)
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



# ---------------------------------------------------------------- Remich
REMICH = 'https://bierger.remich.lu'
VERB = re.compile(r'(Approbation|Adaptation|Modification|Engagement|Création|Fixation|Remplacement|Réaménagement|Arrêt|Nomination|'
                  r'Désignation|Allocation|Établissement|Etablissement|Vote|Acquisition|Vente|Présentation|Avis|Décision|Prolongation|'
                  r'Renouvellement|Mise|Accord|Augmentation|PAP|PAG|Projet|Démission|Affectation|Proposition|Introduction|Octroi|'
                  r'Participation|Convention|Contrat|Règlement|Résiliation|Délibération|Motion|Constitution)\b')
R_JA = re.compile(r'\(?\s*(\d+)\s+voix\s+(?:pour|oui)\b', re.I)
R_FRAGE_NR = re.compile(r'(\d+)(?:re|e|ère)\s+question\s+du\s+parti\s*[«"“]?\s*([^»"”\n]{2,25})', re.I)
R_FRAGEN = re.compile(r'questions?\s+(?:introduites?|posées?)\s+par\s+(?:le|les)\s+(?:parti|groupe)s?\s*(?:politiques?)?\s*[«"“]?\s*([^»"”\n,.]{2,25})', re.I)


def remich_blaetter(get):
    h = get(REMICH + '/de/publications/')
    out = []
    for href in re.findall(r'href="(https?://bierger\.remich\.lu/wp-content/uploads/[^"]+\.pdf)"', h):
        if 'buet' in href.lower():
            m = re.search(r'/uploads/sites/\d+/(20\d\d)/(\d\d)/', href)
            u = href.replace('http://', 'https://')
            if m and (m.group(1), m.group(2)) >= ('2023', '06') and u not in out:
                out.append(u)
    return sorted(out)


def parse_buet(text, partei_id, start='2023-07-01'):
    """Remich "De Buet" (pdftotext ohne -layout): je Sitzung die nicht einstimmigen Beschlüsse mit Stimmenzahl
    und die Anfragen der Parteien. Das Blatt nennt nicht, wer wie gestimmt hat."""
    zs = re.sub(r'[\x00-\x08\x0b-\x1f]', '', text.replace('\f', '\n')).split('\n')
    koepfe = [i for i, z in enumerate(zs) if re.match(r'\s*S[ÉE]ANCE DU CONSEIL COMMUNAL', z)]
    out = []
    for n, k in enumerate(koepfe):
        ende = koepfe[n + 1] if n + 1 < len(koepfe) else min(len(zs), k + 1500)
        m = re.search(r'(\d\d)\.(\d\d)\.\s*\n?\s*(20\d\d)', '\n'.join(zs[max(0, k - 6):k + 80]))
        if not m:
            continue
        d = f'{m.group(3)}-{m.group(2)}-{m.group(1)}'
        if d < start:
            continue
        block = zs[k:ende]
        # Ende der Sitzung: nächste Rubrik außerhalb des Gemeinderats (Seitenkopf allein reicht nicht)
        punkte, fragen, gesehen = [], {}, set()
        for j, z in enumerate(block):
            for f in R_FRAGE_NR.finditer(z):
                pid = partei_id(f.group(2))
                if pid and (pid, f.group(1)) not in gesehen:
                    gesehen.add((pid, f.group(1)))
                    fragen[pid] = fragen.get(pid, 0) + 1
            for f in R_FRAGEN.finditer(z):
                pid = partei_id(f.group(1))
                if pid and not any(g[0] == pid for g in gesehen):
                    gesehen.add((pid, 'block'))
                    fragen[pid] = fragen.get(pid, 0) + 1
            sm = R_JA.search(z)
            if not sm:
                continue
            rest = (z[sm.end():] + ' ' + ' '.join(block[j + 1:j + 2]))[:120]
            rest = rest.split(')')[0]
            nein = re.search(r'(\d+)\s+(?:voix\s+)?contre', rest)
            ent = re.search(r'(\d+)\s+abstentions?', rest)
            andere = re.search(r'(\d+)\s+voix\s+(?:pour\s+d.autres|aucun)', rest)
            ja = int(sm.group(1))
            nein, ent = int(nein.group(1)) if nein else 0, int(ent.group(1)) if ent else 0
            if not nein and not ent:
                continue  # nur Ja-Stimmen (z. B. Wahl einer Person): kein Gegenvotum erkennbar
            teile = [z[:sm.start()].strip(' (')]
            a = j - 1
            while a >= 0 and not VERB.match(teile[0]) and block[a].strip() and len(teile) < 6:
                teile.insert(0, block[a].strip())
                a -= 1
            if not VERB.match(teile[0]) and not teile[0]:
                continue
            titel = re.sub(r'-\s+(?=[a-zé])', '', re.sub(r'\s+', ' ', ' '.join(t for t in teile if t))).strip(' :–-(')
            titel = re.sub(r'^(?:[A-ZÉ][\w’\'-]+\s+)+[A-ZÉ]{2,}[\w-]*\s+absente?s?\s+', '', titel)
            if titel and not (titel[0].isupper() or titel[0] in '«"' or VERB.match(titel)):
                titel = '… ' + titel
            if not titel or re.search(r'[äöüß]|Stimmen', titel):
                continue
            key = (titel[:60], ja, nein, ent)
            if key in gesehen:
                continue
            gesehen.add(key)
            punkte.append({'nr': str(len(punkte) + 1), 'titel': titel[:400], 'entscheidung': '',
                           'ergebnis': 'angenommen' if ja > nein else 'abgelehnt', 'einstimmig': False,
                           'stimmen': {'ja': ja, 'nein': nein, 'enthaltung': ent}, 'ohne_parteien': True,
                           **({'andere_kandidaten': int(andere.group(1))} if andere else {})})
        out.append({'datum': d, 'punkte': punkte, 'fragen': fragen})
    return out
