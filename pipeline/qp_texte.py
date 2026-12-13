#!/usr/bin/env python3
"""Volltexte schriftlicher parlamentarischer Fragen und Antworten (2013–heute).

Quelle: data.public.lu „Détail des questions et réponses parlementaires incluant le texte complet“ (CC0),
je Legislatur eine XLSX-Datei (Spalten Legislature, NumQuestion, DateDepotQ, AuteurQ, PartiPolitique, TexteQ,
TitreQuestion, LangueQ, DateReponse, AuteurR, TexteR, LangueR, lnk_Question, lnk_DocQ, lnk_DocR).

Schreibt <out>/qp_text/<legnr>-<nr // 100>.json  ({nr: {t: Titel, d: Datum, f: Frage, a: Antwort, af: Antwort von, pq: PDF Frage, pa: PDF Antwort}})
und <out>/qp_text/_stand.json (verarbeitete Datei-URLs). Eine Datei wird nur neu geschrieben, wenn sich ihr Inhalt ändert.
Die Seite lädt einen Block erst, wenn jemand eine Frage aufklappt.
"""
import html
import io
import json
import pathlib
import re
import sys
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import abgeordnete_import as A  # noqa: E402  (get, API)

SLUG = 'detail-des-questions-et-reponses-parlementaires-incluant-le-texte-complet'
LEGNR = {'2013_2018': '16', '2018_2023': '17', '2023_2028': '18', '2028_2033': '19'}
MAX = 16000      # Zeichen je Text (Excel-Zellen sind ohnehin bei ~16 400 gekappt)


def _spalte(ref):
    n = 0
    for ch in ref:
        n = n * 26 + ord(ch) - 64
    return n - 1


def zeilen(xlsx_bytes):
    """Liest das erste Blatt einer XLSX mit Inline-Strings oder Shared Strings, ohne Zusatzpakete."""
    z = zipfile.ZipFile(io.BytesIO(xlsx_bytes))
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        ss = z.read('xl/sharedStrings.xml').decode('utf-8')
        shared = [html.unescape(''.join(re.findall(r'<t[^>]*>(.*?)</t>', si, re.S))) for si in re.findall(r'<si>(.*?)</si>', ss, re.S)]
    sh = z.read('xl/worksheets/sheet1.xml').decode('utf-8')
    for row in re.finditer(r'<row[^>]*>(.*?)</row>', sh, re.S):
        werte = {}
        for c in re.finditer(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', row.group(1), re.S):
            inhalt = c.group(3) or ''
            if 't="s"' in c.group(2):
                v = re.search(r'<v>(\d+)</v>', inhalt)
                text = shared[int(v.group(1))] if v else ''
            elif '<t' in inhalt:
                text = html.unescape(''.join(re.findall(r'<t[^>]*>(.*?)</t>', inhalt, re.S)))
            else:
                v = re.search(r'<v>(.*?)</v>', inhalt, re.S)
                text = html.unescape(v.group(1)) if v else ''
            werte[_spalte(c.group(1))] = text
        if werte:
            yield [werte.get(i, '') for i in range(max(werte) + 1)]


def _text(s):
    s = (s or '').replace('_x000D_', '').replace('\r', '')
    s = '\n'.join(x.strip() for x in s.replace('|', '\n').split('\n'))
    s = re.sub(r'\n{3,}', '\n\n', s).strip()
    return s[:MAX] + (' …' if len(s) > MAX else '')


def _url(u):
    u = (u or '').strip()
    return u if re.match(r'https://(www\.chd\.lu|wdocs-pub\.chd\.lu)/', u) else ''


def run(out):
    out = pathlib.Path(out) / 'qp_text'
    out.mkdir(parents=True, exist_ok=True)
    stand_f = out / '_stand.json'
    stand = json.loads(stand_f.read_text(encoding='utf-8')) if stand_f.exists() else {}
    d = json.loads(A.get(A.API.format(SLUG)))
    neu = geschrieben = 0
    for r in d['resources']:
        if not r['title'].lower().endswith('.xlsx'):
            continue
        if stand.get(r['title']) == r['url']:
            continue
        bloecke = {}
        kopf = None
        for z in zeilen(A.get(r['url'], timeout=600)):
            if kopf is None:
                kopf = {n: i for i, n in enumerate(z)}
                continue
            g = lambda n: z[kopf[n]] if n in kopf and kopf[n] < len(z) else ''
            leg = LEGNR.get(g('Legislature').strip())
            nr = g('NumQuestion').strip()
            if not leg or not nr.isdigit():
                continue
            bloecke.setdefault(f'{leg}-{int(nr) // 100}', {})[nr] = {
                't': ' '.join(g('TitreQuestion').split())[:300], 'd': g('DateDepotQ').strip()[:10], 'f': _text(g('TexteQ')), 'a': _text(g('TexteR')), 'af': ' '.join(g('AuteurR').split())[:300],
                'pq': _url(g('lnk_DocQ')), 'pa': _url(g('lnk_DocR'))}
            neu += 1
        for name, inhalt in bloecke.items():
            f = out / f'{name}.json'
            s = json.dumps(dict(sorted(inhalt.items(), key=lambda x: int(x[0]))), ensure_ascii=False, separators=(',', ':'))
            if not f.exists() or f.read_text(encoding='utf-8') != s:
                f.write_text(s, encoding='utf-8'); geschrieben += 1
        stand[r['title']] = r['url']
    stand_f.write_text(json.dumps(stand, ensure_ascii=False, indent=1), encoding='utf-8')
    print('QP-Volltexte:', neu, 'Fragen gelesen,', geschrieben, 'Blockdateien geschrieben')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
