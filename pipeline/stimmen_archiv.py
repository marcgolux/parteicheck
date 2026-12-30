#!/usr/bin/env python3
"""Namentliche Abstimmungen vor 10/2021 aus dem Chamberblietchen (Compte rendu der öffentlichen Sitzungen).

Das Open-Data-Archiv der Einzelstimmen (Datensatz 109) beginnt am 20.10.2021. Ältere namentliche Abstimmungen
stehen nur im Sitzungsbericht: „Ont voté oui: MM. …; … Ont voté non: … Se sont abstenus: …“.
Dieses Skript liest die als Text gewandelten Sitzungsberichte (pdftotext, ohne -layout) und schreibt
src/data/stimmen_archiv.json. Die Berichte abgeschlossener Sitzungsperioden ändern sich nicht mehr, deshalb
wird die Datei einmal erzeugt und liegt im Quell-Branch; abgeordnete_import.py liest sie.

Aufruf: python3 stimmen_archiv.py <ordner mit JJJJ-JJJJ.txt> <ausgabe.json>
"""
import collections
import json
import re
import sys
import unicodedata
from pathlib import Path

MONATE = {'janvier': 1, 'fevrier': 2, 'mars': 3, 'avril': 4, 'mai': 5, 'juin': 6, 'juillet': 7, 'aout': 8,
          'septembre': 9, 'octobre': 10, 'novembre': 11, 'decembre': 12}
QUELLE = 'https://data.public.lu/fr/datasets/chamberblietchen-globalise-par-session-legislative/'

_DATUM = r'(\d{1,2})(?:er|ER|ère)?\s+([A-Za-zÀ-ÿ]+)\s+((?:19|20)\d\d)'
KOPF = re.compile(r'^(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\s*,?\s*' + _DATUM + r'\s*$', re.I | re.M)
SEANCE = re.compile(r'^\x0c?(?:(\d+)\s*(?:E|e|re|ère|RE)?\s+SÉANCE|SÉANCE\s+0?(\d+)|Séance (\d+))(?:\s*\|.*)?\s*$', re.M)
TITEL_SEANCE = re.compile(r'^(\d+)(?:e|ère|re|E)\s+séance\s*,\s*\w+(?:\s+' + _DATUM + r')?\s*$', re.M)
DATUM_ZEILE = re.compile(r'^' + _DATUM + r'\s*$', re.M)
KAT = re.compile(r'(Ont voté oui|A voté oui|Ont voté non|A voté non|Se sont abstenu(?:e)?s|S[\'’‘]est abstenue?)\s*:', re.I)
KAT_WERT = {'oui': 'j', 'non': 'n', 'abst': 'e'}
VERBINDER = {'et', 'mm.', 'm.', 'mme', 'mmes', 'mlle', 'mlles', 'par', 'épouse', 'de', 'del', 'di', 'da', 'van', 'von', 'le', 'la', 'du', "d'", 'des'}


def _ascii(s):
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()


def _datum(t, m, j):
    mo = MONATE.get(_ascii(m))
    if not mo:
        return ''
    return f'{int(j):04d}-{mo:02d}-{int(t):02d}'


def seance_daten(txt):
    """Deckblätter der Hefte: „1ère séance, mardi / 2e séance, mardi …“, darunter die Daten in derselben Reihenfolge."""
    karte = {}
    zeilen = txt.split('\n')
    i = 0
    while i < len(zeilen):
        m = TITEL_SEANCE.match(zeilen[i])
        if not m:
            i += 1
            continue
        nrs = []
        j = i
        while j < len(zeilen) and j < i + 40:
            m2 = TITEL_SEANCE.match(zeilen[j])
            if m2:
                nrs.append([int(m2.group(1)), _datum(*m2.group(2, 3, 4)) if m2.group(2) else ''])
            elif nrs and DATUM_ZEILE.match(zeilen[j]) is None and zeilen[j].strip() and len(nrs) and j - i > 25:
                break
            j += 1
        daten = [_datum(*d.groups()) for d in DATUM_ZEILE.finditer('\n'.join(zeilen[i:j]))]
        offen = [n for n in nrs if not n[1]]
        for n, d in zip(offen, daten):
            n[1] = d
        for n, d in nrs:
            if d:
                karte.setdefault(n, d)
        i = j
    return karte


NICHT_NAMEN = re.compile(r'Président|Ministre|Exposé|Débat|Sommaire|Rapporteur|Secrétaire|Communications|Question|Motion|Ordre|Vote|Projet|séance|Séance|Chamber|Conseil|Commission')
HARTER_STOP = re.compile(r'^\s*(?:\x0c)?(?:Séance \d+|SÉANCE \d+|\d+E? SÉANCE)\s*$|Fin de la séance|^Présidence|^Sommaire|voté oui')


BEKANNT = set()


def squash(s):
    return re.sub(r'[^a-z]', '', unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower())


def zerlege(text):
    """Zerlegt Text gierig in bekannte Namen (Squash-Schlüssel), unbekannte Wörter fallen weg."""
    text = re.sub(r'(?<=[a-zàâäçéèêëîïôöûüÿ])(et|épouse)\s+(?=[A-ZÀ-Ý])', r' \1 ', text)
    t = [x for x in re.split(r'[\s,;()]+', text) if x and x not in ('et', 'épouse', 'M.', 'MM.', 'Mme', 'Mmes')]
    out, i = [], 0
    while i < len(t):
        for j in range(min(len(t), i + 6), i, -1):
            k = squash(''.join(t[i:j]))
            if len(k) >= 6 and k in BEKANNT:
                out.append(k); i = j
                break
        else:
            i += 1
    return out


def _namenszeile(z, fortsetzung=False):
    if BEKANNT:
        if ':' in z or NICHT_NAMEN.search(z):
            return False
        roh = re.sub(r'\(\s*par[^)]*\)?', ' ', z)
        roh = re.sub(r'\b(MM|M|Mmes|Mme|Mlles|Mlle)\b\.?|\bet\b|\bépouse\b', ' ', roh)
        w = [x for x in re.split(r'[\s,;.()]+', roh) if x]
        if len(w) <= 2:
            return True
        treffer = zerlege(roh)
        return bool(treffer) and len(treffer) * 2 + 2 >= len(w) * 0.6
    z = re.sub(r'\([^)]*\)?', ' ', z)
    if ':' in z or NICHT_NAMEN.search(z):
        return False
    w = [x for x in re.split(r'[\s,;.]+', z) if x]
    if not w:
        return True
    if any(re.search(r'\d', x) for x in w):
        return False
    if fortsetzung and w[0][0].islower():
        w = w[1:]
    gut = sum(1 for x in w if x[0].isupper() or x.lower() in VERBINDER or x.lower().rstrip('.') in VERBINDER)
    return gut / max(len(w), 1) >= 0.85


def _seitenkopf(z):
    s = z.strip().lstrip('\x0c')
    return (not s or s.startswith('www.') or s.startswith('w w w') or 'SÉANCE' in s or s.startswith('Séance ')
            or 'Compte rendu' in s or KOPF.match(s) is not None or re.fullmatch(r'[\d\s|]+', s) is not None
            or re.fullmatch(r'(?:LUNDI|MARDI|MERCREDI|JEUDI|VENDREDI),?|\d{1,2} [A-ZÉÛ]+ \d{4}', s) is not None or s in ('d\'Chamber online op',))


STOPWORT = {'Här', 'President', 'Merci', 'Madamm', 'Chambre', 'Députés', 'Jo', 'Neen', 'Nee', 'Mercredi', 'Mardi', 'Jeudi', 'Lundi',
            'Vendredi', 'Siège', 'SA', 'Journal', 'Den', 'Dir', 'Déi', 'Minister', 'Ministre', 'Président', 'Budget', 'Luxembourg', 'Stëmmen', 'Le', 'La', 'Les'}
GRUPPENSTART = re.compile(r'^\s*(MM\.|Mmes?\b|M\.|Mlles?\b)')


def namen(segment):
    """„MM. Jean-Paul Schaaf (par M. X), Mme Y et M. Z“ → ['Jean-Paul Schaaf', 'Y', 'Z']"""
    s = segment.replace('\xad', '').replace('­', '')
    s = re.sub(r'\(\s*par[^)]*\)?', ' ', s)
    s = re.sub(r'\([^)]*\)', ' ', s)
    s = re.sub(r'\b(MM|M|Mmes|Mme|Mlles|Mlle)\b\.?', ',', s)
    s = re.sub(r'(?<=[a-zàâäçéèêëîïôöûüÿ])(et|épouse)\s+(?=[A-ZÀ-Ý])', r' \1 ', s)
    s = re.sub(r'\bet\b', ',', s)
    s = re.sub(r'\bépouse\b', ' ', s)
    out = []
    for x in re.split(r'[,;]', s):
        x = ' '.join(x.replace('.', ' ').split())
        if len(x) >= 4 and ' ' in x:
            out.append(x)
    return out


def liste(text):
    if not BEKANNT:
        return namen(text)
    text = re.sub(r'\(\s*par[^)]*\)?', ' ', text.replace('\xad', ''))
    return list(dict.fromkeys(zerlege(text)))


def bloecke(txt):
    """Liefert (start, ende, {j|n|e: [namen]}) je namentlicher Abstimmung.

    Zweispaltiger Satz: die Gruppen einer Liste stehen im Text nicht immer am Stück (Seitenumbruch, Spalten
    durcheinander). Deshalb: Namenszeilen sammeln, fremde Zeilen überspringen, Ende am harten Stopp (nächste
    Sitzung, nächste Abstimmung) oder wenn die im Ergebnissatz genannte Zahl erreicht ist.
    """
    res = []
    treffer = list(re.finditer(r'(?:Ont|A) voté oui\s*:', txt))
    for ti, m in enumerate(treffer):
        if res and m.start() < res[-1][1]:
            continue
        soll = ergebnis(txt[max(0, m.start() - 3000):m.start()])
        soll_summe = sum(soll.values()) if soll else 0
        grenze = treffer[ti + 1].start() if ti + 1 < len(treffer) else len(txt)
        teile = [['j', '']]   # [kategorie oder None (verwaiste Gruppe), text]
        geschlossen = set()
        pos = m.end()
        fremd = 0
        letzte = ''
        zeilen = txt[pos:min(grenze, pos + 25000)].split('\n')
        verbraucht = 0
        anzahl = lambda: sum(len(liste(x[1])) for x in teile)
        for i, z in enumerate(zeilen):
            verbraucht += len(z) + 1
            if i and HARTER_STOP.search(z):
                break
            km = KAT.search(z)
            if km and i:
                teile[-1][1] += ' ' + z[:km.start()]
                k = km.group(1).lower()
                teile.append(['j' if 'oui' in k else 'n' if 'non' in k else 'e', ''])
                z = z[km.end():]
                fremd = 0
            elif i:
                if _seitenkopf(z):
                    continue
                fort = bool(letzte) and not letzte.rstrip().endswith((',', ';', '.')) and z[:1].islower()
                punkt = teile[-1][0] in geschlossen or (teile[-1][0] is None and teile[-1][1].rstrip().endswith('.'))
                if not _namenszeile(z, fort):
                    fremd += 1
                    if fremd > (12 if punkt else 150):
                        break
                    continue
                if punkt or teile[-1][1].rstrip().endswith(';') and teile[-1][0] is None:
                    if not GRUPPENSTART.match(z):
                        fremd += 1
                        if fremd > 12:
                            break
                        continue
                    if punkt:
                        teile.append([None, ''])
                if fort:
                    teile[-1][1] = teile[-1][1].rstrip()
                    z = z.lstrip()
            teile[-1][1] += ('' if z[:1].islower() and teile[-1][1][-1:].isalpha() else ' ') + z
            letzte = z
            fremd = 0
            st = z.rstrip()
            if st.endswith('.') and not re.search(r'\b(M|MM)\.$', st):
                if teile[-1][0]:
                    geschlossen.add(teile[-1][0])
                n = anzahl()
                if n >= 60:
                    break
        ende = min(pos + verbraucht, grenze)
        kand = [ergebnis(txt[max(0, m.start() - 3000):m.start()]), ergebnis(txt[ende:ende + 900], vorne=True)]
        out = {'j': [], 'n': [], 'e': []}
        waisen = []
        for k, t in teile:
            if k:
                out[k] += liste(t)
            else:
                waisen += [g for g in t.split(';') if liste(g)]
        roh_n = {k: len(v) for k, v in out.items()}
        wn = sum(len(liste(g)) for g in waisen)
        kand = [c for c in kand if c]
        soll = min(kand, key=lambda c: sum(abs(c.get(k, 0) - roh_n[k]) for k in roh_n) + abs(sum(c.values()) - sum(roh_n.values()) - wn)) if kand else {}
        for g in waisen:
            n = liste(g)
            if soll:
                fehl = {k: soll.get(k, 0) - len(out[k]) for k in out}
                passt = [k for k in out if fehl[k] >= len(n)]
                if not passt:
                    continue
                k = min(passt, key=lambda k: fehl[k])
            else:
                k = 'j'
            out[k] += n
        res.append((m.start(), ende, out, soll))
    return res


ZAHL = {'eng': 1, 'enger': 1, 'een': 1, 'engem': 1, 'zwou': 2, 'zwee': 2, 'dräi': 3, 'dräi': 3, 'véier': 4, 'fënnef': 5,
        'sechs': 6, 'siwen': 7, 'aacht': 8, 'néng': 9, 'zéng': 10, 'keng': 0}


def ergebnis(ctx, vorne=False):
    """Genannte Zahlen aus dem Ergebnissatz („mat 40 Jo-Stëmmen, enger Nee-Stëmm an 19 Abstentiounen“)."""
    r = {}
    t = (ctx[:700] if vorne else ctx[-700:]).replace('\n', ' ').replace('-', '').replace('\xad', '')
    if vorne:
        t = t.split('Ont voté oui')[0]
    for wert, rx in (('j', r'Jo\s*Stëmm|voix pour|votes? positifs?|oui'), ('n', r'Nee\s*Stëmm|Neen\s*Stëmm|voix contre|non'),
                     ('e', r'Abstentioun|Enthalung|Abstention|abstention')):
        alle = list(re.finditer(r'(\d+|' + '|'.join(ZAHL) + r')\s+(?:' + rx + ')', t, re.I))
        m = (alle[0] if vorne else alle[-1]) if alle else None
        if m:
            w = m.group(1).lower()
            r[wert] = int(w) if w.isdigit() else ZAHL[w]
    # Amtliches Endergebnis („Résultat définitif après redressement: … adopté par 58 voix pour et 2 voix contre“) geht vor
    rd = list(re.finditer(r'(?:adopté|rejeté|approuvé|accepté)e?s? par (\d+) voix[^.;:]{0,120}', t))
    if rd:
        s = rd[-1].group(0)
        out = {'j': int(rd[-1].group(1)), 'n': 0, 'e': 0}
        m2 = re.search(r'(\d+) voix contre', s)
        if m2:
            out['n'] = int(m2.group(1))
        m2 = re.search(r'(\d+) abstentions?', s)
        if m2:
            out['e'] = int(m2.group(1))
        if re.search(r'rejeté', s) and 'voix pour' not in s and 'contre' not in s:
            out = {'j': 0, 'n': int(rd[-1].group(1)), 'e': out['e']}
        return out
    m = re.search(r'unanimité des (\d+) (?:votants|députés)', t)
    if m:
        return {'j': int(m.group(1)), 'n': 0, 'e': 0}
    m = re.search(r'adopté(?:e)? par (\d+) voix(?: contre (\d+))?(?:,? (?:et )?(\d+) abstentions?)?', t)
    if m:
        return {'j': int(m.group(1)), 'n': int(m.group(2) or 0), 'e': int(m.group(3) or 0)}
    m = re.search(r'(\d+)\s*mol Jo', t)
    if m and 'j' not in r:
        r['j'] = int(m.group(1))
    if 'j' not in r and re.search(r'unanim|eestëmmeg|Eestëmmegkeet', t, re.I) and not r:
        r = {'n': 0, 'e': 0}
    return r


GEGENSTAND = [
    ('amendement', re.compile(r'\b[Aa]mendement|\bÄnnerungsantrag')),
    ('motion', re.compile(r'\bMotioun|\b[Mm]otion\b')),
    ('resolution', re.compile(r'\bResolutioun|\b[Rr]ésolution\b')),
    ('ordre_du_jour', re.compile(r"[Oo]rdre du jour|Dagesuerdnung")),
    ('loi', re.compile(r"[Vv]ote sur l'ensemble|Gesetzesprojet|[Pp]rojet de loi|[Pp]roposition de loi|Propositioun de loi")),
]
NR = re.compile(r'(?:[Pp]rojet|[Pp]roposition|Propositioun|Projet)\s+de\s+loi\s*(?:n°\s*|N°\s*)?(\d{4})(?!\d)')


def gegenstand(ctx):
    nah = ctx[-1500:]
    typ, best = 'loi', -1
    for t, rx in GEGENSTAND:
        for m in rx.finditer(nah):
            if m.start() > best:
                typ, best = t, m.start()
    nrs = NR.findall(ctx[-6000:])
    return typ, (nrs[-1] if nrs else '')


def lese(txt, session):
    karte = seance_daten(txt)
    lo, hi = f'{session[:4]}-08-01', f'{session[5:9]}-12-31'
    ereignisse = [(m.start(), 'k', _datum(*m.groups())) for m in KOPF.finditer(txt)]
    ereignisse += [(m.start(), 's', int(m.group(1) or m.group(2) or m.group(3))) for m in SEANCE.finditer(txt)]
    ereignisse.sort()
    stimmen = []
    letzte_ende = 0
    bl = bloecke(txt)
    ei = 0
    kopf, kopf_s, seance = '', None, None
    for start, ende, kat, erg in bl:
        while ei < len(ereignisse) and ereignisse[ei][0] < start:
            _, art, w = ereignisse[ei]
            if art == 'k' and lo <= w <= hi:
                kopf, kopf_s = w, seance
            elif art == 's':
                seance = w
            ei += 1
        if kopf and kopf_s == seance:      # Seitenkopf nach der letzten Sitzungsmarke (oder Heft ohne Marken)
            datum, genau = kopf, True
        elif seance in karte and lo <= karte[seance] <= hi:
            datum, genau = karte[seance], True
        else:
            datum, genau = kopf, False
        ctx = txt[max(letzte_ende, start - 8000):start]
        typ, nr = gegenstand(ctx)
        letzte_ende = ende
        stimmen.append({'datum': datum, 'genau': genau, 'seance': seance, 'typ': typ, 'nr': nr, 'genannt': erg,
                        'j': kat['j'], 'n': kat['n'], 'e': kat['e']})
    return stimmen


def run(ordner, ziel, register=None, urls=None):
    """register: Liste bekannter Namen („Vorname Nachname“), z. B. aus data/chd/abgeordnete.json."""
    urls = urls or {}
    dateien = [f for f in sorted(Path(ordner).glob('*.txt')) if re.fullmatch(r'\d{4}-\d{4}', f.stem) and f.stem < '2022-2023']
    texte = {f.stem: f.read_text(encoding='utf-8', errors='replace') for f in dateien}
    anzeige = lerne(texte, register)
    # Durchgang 2: nur bekannte Namen
    alle = []
    for s, t in texte.items():
        st = lese(t, s)
        for v in st:
            v['session'] = s
            for k in 'jne':
                v[k] = list(dict.fromkeys(anzeige[x] for x in v[k]))
        alle += st
        print(s, len(st), 'Blöcke,', sum(1 for v in st if v['datum']), 'mit Datum,', sum(1 for v in st if v['genau']), 'genau')
    # Prüfung gegen den Ergebnissatz: 2 = Zahlen stimmen genau, 1 = höchstens 2 Namen Abweichung,
    # 0 = kein Ergebnissatz gefunden (plausibel: 20–60 Namen); alles andere wird verworfen.
    behalten = []
    for v in alle:
        g = v['genannt']; p = {k: len(v[k]) for k in 'jne'}; summe = sum(p.values())
        if 'j' in g:
            d = sum(abs(p[k] - g[k]) for k in g)
            v['pruef'] = 2 if d == 0 and all(p[k] == 0 for k in 'jne' if k not in g) else 1 if d <= 2 else -1
        else:
            ok = all(p[k] == g[k] for k in g) and 20 <= summe <= 60
            v['pruef'] = 0 if ok else -1
        if v['pruef'] >= 0 and v['datum'] and summe <= 60:
            behalten.append(v)
    print(len(behalten), 'von', len(alle), 'behalten:', collections.Counter(v['pruef'] for v in behalten))
    alle = behalten
    nam = sorted({n for v in alle for k in 'jne' for n in v[k]})
    ix = {n: i for i, n in enumerate(nam)}
    out = {'quelle': QUELLE, 'pdf': urls, 'namen': nam,
           'felder': ['datum', 'datum_genau', 'session', 'seance', 'gegenstand', 'projet_nr', 'pruefung', 'stimmen'],
           'stimmen': [[v['datum'], int(v['genau']), v['session'], v['seance'] or 0, v['typ'], v['nr'], v['pruef'],
                        {k: [ix[n] for n in v[k]] for k in 'jne'}] for v in alle]}
    Path(ziel).write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(len(alle), 'Abstimmungen,', len(nam), 'Namen →', ziel)


def lerne(texte, register):
    """Durchgang 1: grob lesen, häufige Namensformen lernen; setzt BEKANNT, liefert Schlüssel → Anzeigename."""
    BEKANNT.clear()
    haeufig = collections.Counter()
    roh = collections.defaultdict(collections.Counter)
    for s, t in texte.items():
        for _, _, kat, _ in bloecke(t):
            for v in kat.values():
                for n in v:
                    haeufig[squash(n)] += 1; roh[squash(n)][n] += 1
    anzeige = {}
    for n in register or []:
        teile = n.split()
        for k in {squash(n), squash(' '.join(teile[1:] + teile[:1]))}:
            BEKANNT.add(k); anzeige.setdefault(k, n)
    def namensform(n):
        w = n.replace('-', ' ').split()
        return 2 <= len(w) <= 5 and all(x[:1].isupper() and (len(x) < 3 or not x.isupper()) for x in w if x not in ('de', 'di', 'del', 'da', 'van', 'von')) \
            and not STOPWORT.intersection(w)
    kand = {k for k, c in haeufig.items() if c >= 3 and len(k) >= 6 and namensform(roh[k].most_common(1)[0][0])}
    alle_k = kand | BEKANNT
    zusammen = {k for k in kand if k not in BEKANNT and (
        any(k[:i] in alle_k and (k[i:] in alle_k or k[i:].startswith('et') and k[i + 2:] in alle_k) for i in range(6, len(k) - 5))
        or any(k[i:] in alle_k for i in range(1, 11))
        or k.endswith('et') and k[:-2] in alle_k)}
    for k, c in haeufig.items():
        if k in kand and k not in zusammen:
            BEKANNT.add(k); anzeige.setdefault(k, roh[k].most_common(1)[0][0])
    return anzeige


if __name__ == '__main__':
    reg = [p['name'] for p in json.load(open(sys.argv[3]))['personen']] if len(sys.argv) > 3 else None
    run(sys.argv[1], sys.argv[2], reg)
