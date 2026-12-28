#!/usr/bin/env python3
"""Doppelte parlamentarische Fragen: Fälle, in denen eine schon beantwortete Frage innerhalb von zwölf Monaten erneut zugelassen wurde.

Maßstab ist Artikel 79 (5) des Règlement de la Chambre: Eine beantwortete Frage darf in derselben Legislatur nicht „dans les mêmes
conditions“ erneut gestellt werden, bevor zwölf Monate seit der Antwort vergangen sind. Verglichen werden schriftliche und dringende Fragen.
Jeder Treffer erfüllt: gleiche Legislatur, frühere Frage beantwortet, spätere Frage 1–365 Tage nach dieser Antwort eingereicht und selbst beantwortet.

Arten:
  gleich    dieselben Fragen (fast) wortgleich; von Hand geprüft (src/data/doppelte_fragen.json, „gleiche_fragen“ mit Grund)
  minister  die Antwort auf die spätere Frage verweist auf die Antwort zur früheren; umfang „ganz“ (von Hand geprüft) oder „teil“
  titel     gleicher Titel und gleicher Adressat, aber kein Volltext offen (vor 2013, ab März 2025); ungeprüft

Eingabe: <chd>/fragen.json (aktivitaet_import.py), <chd>/qp_text/ (qp_texte.py). Ausgabe: src/site/data/doppelt/fragen.json
Aufruf von Hand: python3 pipeline/doppelte_fragen.py <pfad zu data/chd>. Neue Treffer der Art „minister“ vor dem Veröffentlichen lesen und
falsche in „ausschluss“ eintragen.
"""
import collections
import datetime
import json
import pathlib
import re
import sys
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parent.parent
TAG = datetime.date.fromisoformat
FRIST = 365
NUMMER = r"(?:n[°o]s?\.?|nr\.?|num[ée]ro|nummer)\s*((?:\d[\d\s.]{0,5}\d)(?:\s*(?:,|et|an|und|a|&|/)\s*(?:n[°o]\.?|nr\.?)?\s*\d{3,4})*)"
VERWEIS = re.compile(r"(question|fro|froen|frage|q\.?p\.?)[^.;]{0,60}?" + NUMMER, re.I)
SPRACHE = re.compile(r"verw[eiéi]+s|renvo|référ|refer|schonn?\b|scho\b|déjà|beäntwert|beantwort|même (sujet|objet|teneur)|selw(e|ë)cht|gläich|identi|bereits|reprend|"
                     r"entnomm|entnehm|consulter|erëmhuelen", re.I)
GRENZE = re.compile(r"(?<!\bn)(?<!\bN)(?<!Nr)(?<!nr)(?<!\bM)(?<!\bcf)(?<!\bart)(?<!\d)[.;?!]\s+(?=[A-ZÀÉ„«a])|\n|(?<=\d{4})[.;]\s+(?=[A-ZÀÉ])")


def nummern(s):
    return [str(int(n)) for n in re.findall(r'\d{3,4}', re.sub(r'(?<=\d)[ .](?=\d{3}\b)', '', s))]


def satz(text, pos):
    a = max([0] + [m.end() for m in GRENZE.finditer(text) if m.end() <= pos])
    e = next((m.start() + 1 for m in GRENZE.finditer(text) if m.start() > pos + 15), len(text))
    s = re.sub(r'\s*\{\s*<A HREF=[^>]*>.*?</A>\s*\}?', '', text[a:e], flags=re.S | re.I)
    s = ' '.join(s.split()).replace('&amp;', '&')
    return s if len(s) <= 420 else s[:420].rsplit(' ', 1)[0] + ' …'


def norm(t):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode().lower()))


def run(chd):
    chd = pathlib.Path(chd)
    kur = json.loads((ROOT / 'src/data/doppelte_fragen.json').read_text(encoding='utf-8'))
    fragen = [q for q in json.loads((chd / 'fragen.json').read_text(encoding='utf-8')) if q['typ'] in ('schriftlich', 'dringend')]
    text = {}
    for f in (chd / 'qp_text').glob('[0-9]*.json'):
        for nr, x in json.loads(f.read_text(encoding='utf-8')).items():
            text[f.stem.split('-')[0], nr] = x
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

    def in_frist(neu, alt):
        if neu['legislatur'] != alt['legislatur'] or not alt['antwort'] or not neu['antwort']:
            return False
        return 1 <= (TAG(neu['datum']) - TAG(alt['antwort'])).days <= FRIST

    def kurz(q, k=None):
        r = {'nr': int(q['nr']), 'd': q['datum'], 'a': q['antwort'], 't': q['titel'], 'von': q['autoren'], 'p': q['parteien'], 'an': list(dict.fromkeys(q['an']))}
        if k in text:
            r['b'] = f'{k[0]}-{int(k[1]) // 100}'       # Blockdatei in data/chd/qp_text
            r.update({n: text[k][n] for n in ('pq', 'pa') if text[k][n]})
        return r

    faelle = {}

    def fall(k, neu, art):
        return faelle.setdefault((neu['legislatur'], k or neu['nr'], neu['datum']), dict(kurz(neu, k), l=neu['legislatur'], art=art, vor=[], z=[]))

    def dazu(f, k, alt, neu):
        if int(alt['nr']) not in [v['nr'] for v in f['vor']]:
            f['vor'].append(dict(kurz(alt, k), tage=(TAG(neu['datum']) - TAG(alt['antwort'])).days))

    for paar, grund in kur['gleiche_fragen'].items():
        leg, n, o = re.match(r'(\d+)-(\d+)>(\d+)$', paar).groups()
        k, v = (leg, n), (leg, o)
        assert in_frist(meta[k], meta[v]), paar
        f = fall(k, meta[k], 'gleich'); f['g'] = grund; dazu(f, v, meta[v], meta[k])
    aus = set(kur['ausschluss'])
    for k, x in text.items():
        if k not in meta:
            continue
        for m in VERWEIS.finditer(x['a']):
            jahr = re.findall(r'^[^.;]{0,12}(?:\d{1,2}\.?\s+\S+\s+)(20[012]\d)\b', x['a'][m.end():m.end() + 45])
            for n in nummern(m.group(2)):
                v = (k[0], n)
                if v == k or v not in meta or f'{k[0]}-{k[1]}>{n}' in aus or not in_frist(meta[k], meta[v]):
                    continue
                if jahr and jahr[0] not in (meta[v]['datum'][:4], meta[v]['antwort'][:4]):
                    continue                             # gleiche Nummer aus einer anderen Legislatur
                s = satz(x['a'], m.start())
                if not SPRACHE.search(s):
                    continue
                f = fall(k, meta[k], 'minister'); dazu(f, v, meta[v], meta[k])
                if s not in f['z']:
                    f['z'].append(s)
    for (_, k, _), f in faelle.items():
        name = '-'.join(k)
        if name in kur['zitat']:
            f['z'] = [kur['zitat'][name]]
        if f['z']:
            f['u'] = 'ganz' if name in kur['ganz'] else 'teil'
        # Verweist die spätere Frage selbst offen auf die frühere?
        if any(re.search(rf'(?<!\d)0*{v["nr"]}(?!\d)', text[k]['f']) for v in f['vor']):
            f['s'] = 1
    # ohne Volltext: gleicher Titel, gleicher Adressat
    je = collections.defaultdict(dict)
    for q in fragen:
        je[q['legislatur'], norm(q['titel'])][q['nr'], q['datum']] = q
    mit_text = {(q['legislatur'], q['nr'], q['datum']) for q in meta.values()}
    for gruppe in je.values():
        reihe = sorted(gruppe.values(), key=lambda q: (q['datum'], int(q['nr'])))
        for i, q in enumerate(reihe):
            if (q['legislatur'], q['nr'], q['datum']) in mit_text or not q['legislatur']:
                continue
            alt = [p for p in reihe[:i] if in_frist(q, p) and set(p['an']) & set(q['an'])]
            if alt:
                f = fall(None, q, 'titel')
                k = (alt[-1]['leg'], alt[-1]['nr'])
                dazu(f, k if meta.get(k, {}).get('datum') == alt[-1]['datum'] else None, alt[-1], q)
    liste = sorted(faelle.values(), key=lambda f: (f['d'], f['nr']), reverse=True)
    for f in liste:
        f['vor'].sort(key=lambda v: v['a'], reverse=True)
        f['andere'] = int(not any(set(v['von']) & set(f['von']) for v in f['vor']))
        if not f['z']:
            del f['z']
    # Grundgesamtheit: beantwortete Fragen mit Volltext je Legislatur und Partei (jede Frage je Partei einmal)
    basis, basis_p = collections.Counter(), collections.defaultdict(collections.Counter)
    for q in meta.values():
        if q['antwort'] and q['legislatur']:
            basis[q['legislatur']] += 1
            for p in set(q['parteien']) - {''}:
                basis_p[q['legislatur']][p] += 1
    aus_f = ROOT / 'src/site/data/doppelt'
    aus_f.mkdir(parents=True, exist_ok=True)
    (aus_f / 'fragen.json').write_text(json.dumps({
        'stand': datetime.date.today().isoformat(), 'text_von': min(q['datum'] for q in meta.values()), 'text_bis': max(q['datum'] for q in meta.values()),
        'titel_bis': max(q['datum'] for q in fragen), 'basis': basis, 'basis_partei': basis_p, 'faelle': liste}, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(len(liste), 'Fälle', collections.Counter((f['art'], f['l']) for f in liste))


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
