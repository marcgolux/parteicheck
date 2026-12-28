#!/usr/bin/env python3
"""Doppelte parlamentarische Fragen: gleicht jede schriftliche oder dringende Frage ab der Legislatur 2018–2023 mit allen früheren ab.

Maßstab ist Artikel 79 (5) des Règlement de la Chambre: Eine beantwortete Frage darf in derselben Legislatur nicht „dans les mêmes
conditions“ erneut gestellt werden, bevor zwölf Monate seit der Antwort vergangen sind. Verglichen werden deshalb nur Paare aus derselben
Legislatur, bei denen die spätere Frage 1–365 Tage nach der Antwort auf die frühere eingereicht und selbst beantwortet wurde.
Entscheidend ist der Text der Fragen, nicht ein Verweis des Ministers. Für alle Abgeordneten gelten dieselben Regeln.

Arten (je spätere Frage die stärkste):
  gleich     mindestens eine konkrete Teilfrage wird in der Sache erneut gestellt
  stand      gleiche Frage, aber zu anderen Jahren, Zahlen oder einem neuen Stand
  nachfrage  die spätere Frage nennt die frühere Fragenummer selbst, wiederholt aber keine Teilfrage
  titel      gleicher Titel und gleicher Adressat, aber kein Volltext offen; zählt nicht mit

Einstufung: src/data/doppelte_fragen.json enthält die von Hand gelesenen Paare. Für spätere Fragen bis „geprueft_bis“ gelten nur diese; für neuere
Fragen stuft das Skript selbst ein (Teilfragen-Ähnlichkeit ≥ SCHWELLE) und setzt auto=1. Nach dem Lesen das Paar unter gleich, stand oder
ausschluss eintragen. Über Sprachgrenzen (lb/fr/de) hinweg findet das Skript nur, was dort eingetragen ist.

Eingabe: <chd>/fragen.json (aktivitaet_import.py), <chd>/qp_text/ (qp_texte.py). Ausgabe: <chd>/doppelte_fragen.json
Aufruf: täglich aus import_chd.py, von Hand python3 pipeline/doppelte_fragen.py <data/chd> [--kandidaten], letzteres listet ungeprüfte Paare.
"""
import collections
import datetime
import json
import math
import pathlib
import re
import sys
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parent.parent
TAG = datetime.date.fromisoformat
FRIST = 365
AB_LEG = '17'                   # Legislatur 2018–2023
SCHWELLE, SCHWELLE_TEXT = .8, .3   # an den gelesenen Paaren bis 03/2025 gemessen: 67 von 83 Treffern richtig
GEWICHT = 12                    # so viel gemeinsamer Inhalt (Summe der idf-Werte) muss sein, sonst sind es Floskeln wie „Dans l’affirmative, lesquelles ?“
STAND_TAGE = 90                 # „aktuell“, „bis elo“ usw. gilt erst ab diesem Abstand der Fragen als neuer Stand
NUMMER = r"(?:n[°o]s?\.?|nr\.?|num[ée]ro|nummer)\s*((?:\d[\d\s.]{0,5}\d)(?:\s*(?:,|et|an|und|a|&|/)\s*(?:n[°o]\.?|nr\.?)?\s*\d{3,4})*)"
VERWEIS = re.compile(r"(question|fro|froen|frage|q\.?p\.?)[^.;]{0,60}?" + NUMMER, re.I)
STAND = re.compile(r"\b(aktuell\w*|momentan\w*|am moment|haut|bis elo|bis dato|mëttlerweil|tëschenzäit\w*|zënter|zanter|säit\w*|actuel\w*|entre-temps|depuis|à ce jour|jusqu.à présent|"
                   r"où en (est|sont)|avancement|derzeit\w*|inzwischen|seit\w*|bisher)\b", re.I)
TEILUNG = re.compile(r'(?<=[?])\s+|\n+|(?<=[;.])\s+(?=\d{1,2}[.)]\s)')
WORT = re.compile(r'[a-z]{4,}|(?:19|20)\d\d')
JAHR = re.compile(r'\b20\d\d\b')
# Höflichkeits- und Fragewörter, auf sechs Zeichen gekürzt wie alle Wörter im Vergleich
STOP = {w[:6] for w in '''monsieur madame messieurs mesdames ministre ministres gouvernement peut peuvent pouvez confirmer informer savoir affirmative negative
echeant quelles quels quelle question questions reponse regierung minister ministesch ministeren madamm haren froen parlamentaresch bestategen confirmeieren
matdeelen falls firwat gett ginn sinn goufen gouf wann deem deen dass datt dese desem deser wien weini misst kann kennen huet hunn waert waerten eventuell heifir
gedenkt gedenken herr frau ministerin warum welche welcher wenn bestatigen informations information informatiounen informatioun raisons raison grenn grond details
detail precisions sujet situation situatioun connaissance courant'''.split()}


def nummern(s):
    return [str(int(n)) for n in re.findall(r'\d{3,4}', re.sub(r'(?<=\d)[ .](?=\d{3}\b)', '', s))]


def norm(t):
    return unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode().lower()


def worte(t):
    return {w[:6] for w in WORT.findall(norm(t))} - STOP


def teilfragen(t):
    t = re.sub(r'_x[0-9A-Fa-f]{4}_', ' ', t.replace('&amp;', '&'))
    r = []
    for x in TEILUNG.split(t):
        x = re.sub(r'\s+', ' ', x).strip(' -–•\t')
        if len(x) >= 20 and not x.endswith(':') and (x.endswith('?') or re.match(r'\d{1,2}(\.\d)?\s?[.)]', x)):
            r.append(x)
    return r


def laden(chd):
    """→ alle schriftlichen Fragen, Volltexte und die zum Volltext passende Zeile, je ab AB_LEG."""
    fragen = [q for q in json.loads((chd / 'fragen.json').read_text(encoding='utf-8')) if q['typ'] in ('schriftlich', 'dringend')]
    text = {}
    for f in (chd / 'qp_text').glob('[0-9]*.json'):
        leg = f.stem.split('-')[0]
        if int(leg) >= int(AB_LEG):
            for nr, x in json.loads(f.read_text(encoding='utf-8')).items():
                text[leg, nr] = x
    # Nummern kommen je Legislatur mehrfach vor (mündlich, neue Zählung nach den Wahlen): Zeile mit dem nächstliegenden Datum
    zeilen = collections.defaultdict(list)
    for q in fragen:
        zeilen[q['leg'], q['nr']].append(q)
    meta = {}
    for k, x in text.items():
        d = TAG(x['d'])
        nah = sorted(zeilen.get(k, []), key=lambda q: abs((TAG(q['datum']) - d).days))
        if nah and abs((TAG(nah[0]['datum']) - d).days) <= 45:
            meta[k] = dict(nah[0], antwort=max(q['antwort'] for q in nah if q['datum'] == nah[0]['datum']))
    legs = {q['legislatur'] for q in meta.values()}
    return [q for q in fragen if q['legislatur'] in legs], text, meta


def in_frist(neu, alt):
    if neu['legislatur'] != alt['legislatur'] or not alt['antwort'] or not neu['antwort']:
        return False
    return 1 <= (TAG(neu['datum']) - TAG(alt['antwort'])).days <= FRIST


def abgleich(text, meta):
    """→ {(spätere, frühere): (beste Teilfragen-Ähnlichkeit, Textähnlichkeit, [(Ähnlichkeit, Teilfrage neu, Teilfrage alt), …])}"""
    keys = sorted((k for k in meta if meta[k]['antwort']), key=lambda k: (meta[k]['datum'], int(k[1])))
    alle = {k: worte(text[k]['f']) | worte(meta[k]['titel']) for k in keys}
    df = collections.Counter(w for k in keys for w in alle[k])
    idf = {w: math.log(len(keys) / n) for w, n in df.items()}

    def gewicht(ws):
        return sum(idf.get(w, 9) for w in ws)

    def seltene(ws, n):
        return sorted((w for w in ws if df[w] > 1), key=lambda w: (-idf[w], w))[:n]

    tf = {k: [(s, ws, gewicht(ws)) for s in teilfragen(text[k]['f']) if gewicht(ws := worte(s)) >= GEWICHT] for k in keys}
    laenge = {k: math.sqrt(sum(idf[w] ** 2 for w in alle[k])) for k in keys}
    index, r = collections.defaultdict(list), {}
    for k in keys:
        # Kandidaten: mindestens zwei gemeinsame seltene Wörter, im ganzen Text oder in den Teilfragen
        schluessel = set(seltene(alle[k], 25)).union(*(seltene(ws, 5) for _, ws, _ in tf[k]))
        treffer = collections.Counter(j for w in schluessel for j in index[w])
        for j, n in treffer.items():
            if n < 2 or not in_frist(meta[k], meta[j]):
                continue
            paare = []
            for s, a, wa in tf[k]:
                best = None
                for s2, b, wb in tf[j]:
                    gemeinsam = a & b
                    if len(gemeinsam) < 2:
                        continue
                    g = gewicht(gemeinsam)
                    if g >= GEWICHT:
                        x = 2 * g / (wa + wb)
                        if best is None or x > best[0]:
                            best = (x, s, s2)
                if best:
                    paare.append(best)
            if paare:
                paare.sort(key=lambda p: -p[0])
                r[k, j] = (paare[0][0], sum(idf[w] ** 2 for w in alle[k] & alle[j]) / ((laenge[k] * laenge[j]) or 1), paare)
        for w in schluessel:
            index[w].append(k)
    return r


def einstufen(paare, tage):
    """Automatisch für noch nicht gelesene Paare: gleich, stand oder None."""
    sim, doc, stellen = paare
    if sim < SCHWELLE or doc < SCHWELLE_TEXT:
        return None
    for x, neu, alt in stellen:
        if x >= SCHWELLE and not set(JAHR.findall(neu)) - set(JAHR.findall(alt)) and not (tage >= STAND_TAGE and STAND.search(neu)):
            return 'gleich'
    return 'stand'


def run(chd, kandidaten=False):
    chd = pathlib.Path(chd)
    kur = json.loads((ROOT / 'src/data/doppelte_fragen.json').read_text(encoding='utf-8'))
    fragen, text, meta = laden(chd)
    aehnlich = abgleich(text, meta)
    hand = {}
    for art in ('gleich', 'stand', 'ausschluss'):
        for p in kur[art]:
            leg, n, o = re.match(r'(\d+)-(\d+)>(\d+)$', p).groups()
            hand[(leg, n), (leg, o)] = art

    klasse, auto = {}, set()
    for (k, v), art in hand.items():
        if art == 'ausschluss':
            continue
        if k in meta and v in meta and in_frist(meta[k], meta[v]):
            klasse[k, v] = art
        else:
            print('Doppelte Fragen: Eintrag passt nicht zu den Daten:', '-'.join(k), '>', v[1])
    for (k, v), p in aehnlich.items():
        if (k, v) in hand or meta[k]['datum'] <= kur['geprueft_bis']:
            continue
        art = einstufen(p, (TAG(meta[k]['datum']) - TAG(meta[v]['datum'])).days)
        if art:
            klasse[k, v] = art
            auto.add((k, v))
    if kandidaten:
        for (k, v), (sim, doc, stellen) in sorted(aehnlich.items(), key=lambda x: -x[1][0]):
            if (k, v) not in hand and sim >= .7:
                print(f'{k[0]}-{k[1]}>{v[1]} {sim:.2f}/{doc:.2f} {meta[k]["titel"][:60]}\n   neu: {stellen[0][1][:200]}\n   alt: {stellen[0][2][:200]}')

    def genannt(t, k):
        """Frühere Fragen, die der Text mit ihrer Nummer nennt."""
        for m in VERWEIS.finditer(t):
            jahr = re.findall(r'^[^.;]{0,12}(?:\d{1,2}\.?\s+\S+\s+)(20[012]\d)\b', t[m.end():m.end() + 45])
            for n in nummern(m.group(2)):
                v = (k[0], n)
                if v != k and v in meta and in_frist(meta[k], meta[v]) and not (jahr and jahr[0] not in (meta[v]['datum'][:4], meta[v]['antwort'][:4])):
                    yield v
    for k, x in text.items():
        if k in meta and not any(a == k for a, _ in klasse):
            for v in dict.fromkeys(genannt(x['f'], k)):
                klasse[k, v] = 'nachfrage'

    def kurz(q, k=None):
        r = {'nr': int(q['nr']), 'd': q['datum'], 'a': q['antwort'], 't': q['titel'], 'von': q['autoren'], 'p': q['parteien'], 'an': list(dict.fromkeys(q['an']))}
        if k in text:
            r['b'] = f'{k[0]}-{int(k[1]) // 100}'       # Blockdatei in data/chd/qp_text
            r.update({n: text[k][n] for n in ('pq', 'pa') if text[k][n]})
        return r

    faelle, rang = {}, {'gleich': 0, 'stand': 1, 'nachfrage': 2}
    for (k, v), art in klasse.items():
        neu, alt = meta[k], meta[v]
        f = faelle.setdefault(k, dict(kurz(neu, k), l=neu['legislatur'], art=art, vor=[]))
        if rang[art] < rang[f['art']]:
            f['art'] = art
        e = dict(kurz(alt, v), art=art, tage=(TAG(neu['datum']) - TAG(alt['antwort'])).days, selbe=int(bool(set(alt['autoren']) & set(neu['autoren']))))
        stellen = [p for p in aehnlich.get((k, v), (0, 0, []))[2] if p[0] >= .4][:3]
        if stellen and art != 'nachfrage':
            e['tf'] = [[a, b] for _, a, b in stellen]
        if (k, v) in auto:
            e['auto'] = 1
        if v in genannt(text[k]['f'], k):
            e['nennt'] = 1                              # die spätere Frage verweist offen auf die frühere
        if v in genannt(text[k]['a'], k):
            e['mv'] = 1                                 # die Antwort des Ministers verweist auf die frühere
        f['vor'].append(e)
    # ohne Volltext: gleicher Titel, gleicher Adressat
    je = collections.defaultdict(dict)
    for q in fragen:
        je[q['legislatur'], norm(q['titel'])][q['nr'], q['datum']] = q
    mit_text = {(q['legislatur'], q['nr'], q['datum']) for q in meta.values()}
    for gruppe in je.values():
        reihe = sorted(gruppe.values(), key=lambda q: (q['datum'], int(q['nr'])))
        for i, q in enumerate(reihe):
            if (q['legislatur'], q['nr'], q['datum']) in mit_text:
                continue
            alt = [p for p in reihe[:i] if in_frist(q, p) and set(p['an']) & set(q['an'])]
            if alt:
                k = (alt[-1]['leg'], alt[-1]['nr'])
                e = dict(kurz(alt[-1], k if meta.get(k, {}).get('datum') == alt[-1]['datum'] else None), art='titel',
                         tage=(TAG(q['datum']) - TAG(alt[-1]['antwort'])).days, selbe=int(bool(set(alt[-1]['autoren']) & set(q['autoren']))))
                faelle['t', q['nr'], q['datum']] = dict(kurz(q), l=q['legislatur'], art='titel', vor=[e])
    liste = sorted(faelle.values(), key=lambda f: (f['d'], f['nr']), reverse=True)
    for f in liste:
        f['vor'].sort(key=lambda v: (rang.get(v['art'], 0), -v['selbe'], v['tage']))
        # Wer hatte die gleiche Frage vorher gestellt? Zählt nur Einträge der stärksten Art
        f['andere'] = int(not any(v['selbe'] for v in f['vor'] if v['art'] == f['art']))

    # Grundgesamtheit: beantwortete Fragen mit Volltext je Legislatur, Partei und Abgeordnetem (gemeinsame Fragen zählen bei jedem)
    basis, basis_p, basis_a = collections.Counter(), collections.defaultdict(collections.Counter), {}
    for k in sorted(meta, key=lambda k: meta[k]['datum']):
        q = meta[k]
        if q['antwort']:
            basis[q['legislatur']] += 1
            for p in set(q['parteien']) - {''}:
                basis_p[q['legislatur']][p] += 1
            for i, a in enumerate(q['autoren']):
                e = basis_a.setdefault(a, ['', 0])
                e[1] += 1
                if len(q['parteien']) == len(q['autoren']) or len(set(q['parteien'])) == 1:
                    e[0] = q['parteien'][min(i, len(q['parteien']) - 1)] or e[0]     # letzte bekannte Partei
    (chd / 'doppelte_fragen.json').write_text(json.dumps({
        'stand': datetime.date.today().isoformat(), 'geprueft_bis': kur['geprueft_bis'], 'text_von': min(q['datum'] for q in meta.values()),
        'text_bis': max(q['datum'] for q in meta.values()), 'titel_bis': max(q['datum'] for q in fragen), 'basis': basis, 'basis_partei': basis_p,
        'basis_abg': basis_a, 'faelle': liste}, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print('Doppelte Fragen:', len(liste), dict(collections.Counter(f['art'] for f in liste)), len(auto), 'ungeprüft')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd', '--kandidaten' in sys.argv)
