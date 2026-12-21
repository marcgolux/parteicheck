"""Namentliche Abstimmungen aus den Comptes rendus officiels (CRO) der laufenden Legislatur.

Seit Juli 2026 lädt die Chamber den Open-Data-Satz 109 (Einzelstimmen) zwar täglich neu hoch, er endet aber am
15.07.2026. Die Comptes rendus erscheinen weiter (mit ca. 6–8 Wochen Verzug) und enthalten zu jeder elektronischen
Abstimmung die Namenslisten „Ont voté oui / non, Se sont abstenus“. Dieses Modul liest sie für alle Sitzungstage
nach dem letzten 109-Tag und liefert Einträge im Format von abstimmungen.json.

- Heftliste: data/agenda/comptes_rendus.json (vom Agenda-Workflow gepflegt; /sites/default/files ist laut robots.txt erlaubt)
- Parser: stimmen_archiv.py (bloecke/lese), Namen über das Register data/chd/abgeordnete.json
- Cache: data/chd/cro_stimmen.json je PDF-URL (ein Heft wird nur einmal geladen und gelesen)
- pruef 2: Namenslisten passen genau zum genannten Ergebnis; 1: höchstens 2 Namen Abweichung oder Ergebnissatz
  unvollständig („eestëmmeg“); 0: kein Ergebnissatz, aber 50–60 Namen. Rest wird verworfen. Geheime
  Abstimmungen haben keine Liste und fehlen.
Braucht pdftotext (poppler-utils).
"""
import collections
import json
import re
import shutil
import subprocess
import tempfile
import unicodedata
import urllib.request
from pathlib import Path

import stimmen_archiv as S

VERSION = 3   # bei Parser-Änderung erhöhen: Cache wird dann neu aufgebaut


def _norm(s):
    return unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()


def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'parteicheck-import (+https://parteicheck.lu)'})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def text_aus_pdf(url):
    with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
        f.write(_get(url)); f.flush()
        return subprocess.run(['pdftotext', f.name, '-'], capture_output=True, check=True, timeout=300).stdout.decode('utf-8', 'replace')


PUNKT = re.compile(r'^(\d{1,2})\.[\t \x07]+(\S.*)$', re.M)
ENDE_TITEL = re.compile(r'^(?:\t|\x07|\(|Rapport|Exposé|Discussion|Débat ?:|Prise de position|Vote|Motion \d|M\. |Mme |MM\. |An |Här |\d+e séance|\d{1,2}\.\s|[A-ZÉ][\w ]{2,40} ?: )')


ERSTES_WORT = re.compile(r"^(?:\d{4,5}\b|Projet|Proposition|Motion|Résolution|Interpellation|Débat|Heure|Déclaration|Question|Dépôt|Ordre|"
                         r"Ouverture|Clôture|Communication|Hommage|Vérification|Changement|Établissement|Désignation|Octroi|Rapport|"
                         r"Élection|Election|Prise|Présentation|Discussion|Fixation|Composition|Approbation|Nomination|Vote|Pétition|Révision)")


def _sauber(t):
    t = re.sub(r'\xad\s*', '', t).replace('\x07', '').replace('’', "'")
    t = re.sub(r'(?<=\w)p\. ?\d+\s*', '', t)          # Seitenzahl des Sommaires mitten im Wort („prép. 43 sident“)
    t = re.sub(r'\s*\bp\. ?\d+\b\s*', ' ', t)
    return ' '.join(t.split()).strip(' -–')


def tagesordnung(txt):
    """Tagesordnungspunkte „NN. Titel“: echte Punkte stehen im Sommaire und im Sitzungstext (mind. zweimal).

    Liefert [(position, titel)] der Vorkommen im Text, Titel = Fassung des Sommaires (mehrzeilig zusammengesetzt).
    """
    zeilen = txt.split('\n')
    starts, pos = [], 0
    for z in zeilen:
        starts.append(pos); pos += len(z) + 1
    vork = collections.defaultdict(list)
    for i, z in enumerate(zeilen):
        m = PUNKT.match(z)
        if not m or int(m.group(1)) > 40:
            continue
        teile = [m.group(2)]
        for w in zeilen[i + 1:i + 7]:
            if re.match(r'^\s*p\.\s*\d+\s*$', w):
                continue
            if not w.strip() or ENDE_TITEL.match(w) or len(' '.join(teile)) > 300:
                break
            teile.append(w)
        titel = _sauber(' '.join(teile))
        k = _norm(titel)[:24]
        if len(k) >= 12 and ERSTES_WORT.match(titel):
            vork[k].append((starts[i], titel))
    out = []
    for k, ls in vork.items():
        if len(ls) < 2:
            continue
        lang = ls[0][1]     # Fassung im Sommaire: endet sauber; im Sitzungstext läuft der Titel oft in die Rede weiter
        out += [(p, lang) for p, _ in ls]
    return sorted(out)


def punkt_vor(pos, punkte):
    best = ''
    for p, t in punkte:
        if p >= pos:
            break
        best = t
    return best


VOTE_ZEILE = re.compile(r'^(Vote sur[^\n]*)\n([^\n]*)', re.M)


def _vote_text(m):
    z = m.group(1)
    if m.group(2)[:1].islower() and len(m.group(2)) < 60:
        z += ' ' + m.group(2)
    return ' '.join(z.replace('\xad', '').replace('’', "'").split())


def gegenstand_zeile(txt, start, vorher_ende, naechster_start):
    """„Vote sur la motion 1 modifiée“ / „Vote sur l'ensemble du projet de loi 8602 …“ zur Liste ab start.

    Meist steht die Zeile direkt vor der Liste; im zweispaltigen Satz manchmal erst danach (vor der nächsten Liste).
    """
    vor = list(VOTE_ZEILE.finditer(txt, max(vorher_ende, start - 3000), start))
    if vor:
        return _vote_text(vor[-1])
    nach = VOTE_ZEILE.search(txt, start, min(naechster_start, start + 6000))
    return _vote_text(nach) if nach else ''


def kurz(titel, n=70):
    t = re.sub(r'^\d{4,5}\s*[–-]\s*', '', titel)
    t = re.sub(r'^Heure d\'actualité de la sensibilité politique|^Heure d\'actualité du groupe politique', 'HA', t.replace('’', "'"))
    return t if len(t) <= n else t[:n].rsplit(' ', 1)[0] + ' …'


def lies_heft(txt, register):
    """Liefert die Abstimmungen eines Hefts als Liste von Dicts (ohne Parteien, mit Namen)."""
    punkte = tagesordnung(txt)
    session = '2026-2027'
    m = S.KOPF.search(txt)
    if m:
        d = S._datum(*m.groups())
        if d:
            j = int(d[:4]); session = f'{j}-{j + 1}' if d[5:7] >= '08' else f'{j - 1}-{j}'
    gelesen = S.lese(txt, session)
    roh = S.bloecke(txt)
    out = []
    for i, (v, (start, ende, kat, _)) in enumerate(zip(gelesen, roh)):
        vorher_ende = roh[i - 1][1] if i else 0
        naechster = roh[i + 1][0] if i + 1 < len(roh) else len(txt)
        g = v['genannt']; p = {k: len(v[k]) for k in 'jne'}
        summe = sum(p.values())
        doppelt = len(set(v['j']) & set(v['n'])) + len(set(v['j']) & set(v['e'])) + len(set(v['n']) & set(v['e']))
        if 'j' in g and len(g) == 3:
            d = sum(abs(p[k] - g[k]) for k in 'jne')
            pruef = 2 if d == 0 else 1 if d <= 2 else -1
        elif g and 50 <= summe <= 60:      # Ergebnissatz unvollständig („eestëmmeg“, nur Jo-Zahl): genannte Werte müssen passen
            pruef = 1 if all(abs(p[k] - g[k]) <= (0 if g[k] == 0 else 1) for k in g) else -1
        elif not g and 50 <= summe <= 60:  # kein Ergebnissatz gefunden, Listen aber vollzählig
            pruef = 0
        else:
            pruef = -1
        if doppelt:
            pruef = -1
        out.append({'datum': v['datum'], 'genau': v['genau'], 'seance': v['seance'], 'pruef': pruef,
                    'gegenstand': gegenstand_zeile(txt, start, vorher_ende, naechster), 'punkt': punkt_vor(start, punkte), 'nr': v['nr'],
                    'j': [register.get(S.squash(n), n) for n in v['j']], 'n': [register.get(S.squash(n), n) for n in v['n']],
                    'e': [register.get(S.squash(n), n) for n in v['e']]})
    return out


def als_abstimmung(v, partei_von):
    """Format wie abstimmungen.json (code, dossier, art, ergebnis, parteien) plus quelle/pdf."""
    geg, punkt = v['gegenstand'], v['punkt']
    nr = re.search(r'(?:projet|proposition) de loi (\d{4,5})', geg, re.I)
    nr = nr.group(1) if nr else (re.match(r'^(\d{4,5})\s*[–-]', punkt).group(1) if re.match(r'^(\d{4,5})\s*[–-]', punkt) else '')
    mo = re.search(r'motion(?: (\d+))?', geg, re.I)
    renvoi = 'renvoi' in geg.lower()
    if mo:
        code = f"MO {mo.group(1) or ''} - {kurz(punkt)}".replace('MO  -', 'MO -') + (' (renvoi en commission)' if renvoi else '')
        art = 'Motion'
    elif re.search(r'résolution', geg, re.I):
        code = f"RES - {kurz(punkt)}"; art = 'Motion'
    elif nr and re.search(r"l'ensemble", geg):
        code = f"PL {nr} - {kurz(punkt, 60)}"; art = 'Gesetz'
    else:
        code = (geg or 'Vote') + (f' - {kurz(punkt, 50)}' if punkt else ''); art = 'Gesetz' if nr else 'Sonstiges'
    teile = collections.defaultdict(collections.Counter)
    for k, w in (('j', 'ja'), ('n', 'nein'), ('e', 'enthaltung')):
        for n in v[k]:
            teile[partei_von(n)][w] += 1
    tot = collections.Counter(); [tot.update(c) for c in teile.values()]
    titel = re.sub(r'^\d{4,5}\s*[–-]\s*', '', punkt)
    return {'datum': v['datum'], 'code': code, 'dossier': nr, 'art': art,
            'ergebnis': 'angenommen' if tot['ja'] > tot['nein'] else 'abgelehnt',
            'parteien': {p: dict(c) for p, c in teile.items()}, 'titel': titel[:400], 'quelle': 'cro'}


def run(chd, ab_datum, abgeordnete=None):
    """chd: Ordner data/chd. ab_datum: erster Tag ohne 109-Daten. Liefert neue Abstimmungen (Liste)."""
    chd = Path(chd)
    cache_f = chd / 'cro_stimmen.json'
    try:
        cache = json.load(open(cache_f, encoding='utf-8'))
        if cache.get('version') != VERSION:
            cache = {}
    except Exception:
        cache = {}
    hefte = cache.setdefault('hefte', {})
    cache['version'] = VERSION
    cr = json.load(open(chd.parent / 'agenda' / 'comptes_rendus.json', encoding='utf-8'))
    pdfs = sorted({s['pdf'] for d, ls in cr.get('sitzungen', {}).items() if d >= ab_datum for s in ls if s.get('pdf')})
    personen = (abgeordnete or json.load(open(chd / 'abgeordnete.json', encoding='utf-8')))['personen']
    register, partei = {}, {}
    S.BEKANNT.clear()
    for p in personen:
        t = p['name'].split()
        for k in (S.squash(p['name']), S.squash(' '.join(t[1:] + t[:1]))):
            S.BEKANNT.add(k); register.setdefault(k, p['name'])
        partei[p['name']] = p.get('partei') or ''
    pdftotext = shutil.which('pdftotext')
    if not pdftotext:
        print('::warning::pdftotext fehlt (poppler-utils), neue Comptes rendus werden übersprungen')
    for url in pdfs:
        if url in hefte or not pdftotext:
            continue
        try:
            hefte[url] = lies_heft(text_aus_pdf(url), register)
            print('CRO gelesen:', url.rsplit('/', 1)[-1], len(hefte[url]), 'Abstimmungen')
        except Exception as e:
            print('CRO fehlgeschlagen:', url, repr(e))
    json.dump(cache, open(cache_f, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    neu, gesehen = [], collections.Counter()
    for url in pdfs:
        for v in hefte.get(url, []):
            if v['pruef'] < 0 or not v['datum'] or v['datum'] < ab_datum:
                continue
            a = als_abstimmung(v, lambda n: partei.get(n, 'andere'))
            gesehen[(a['datum'], a['code'])] += 1
            if gesehen[(a['datum'], a['code'])] > 1:
                a['code'] += f" [{gesehen[(a['datum'], a['code'])]}]"
            a['pdf'] = url
            neu.append(a)
    # ein Heft kann zwei Sitzungstage enthalten, ein Sitzungstag in zwei Heften stehen: doppelte Listen weg
    eindeutig = {}
    for a in neu:
        eindeutig.setdefault((a['datum'], a['code'], json.dumps(a['parteien'], sort_keys=True)), a)
    return sorted(eindeutig.values(), key=lambda a: a['datum'])
