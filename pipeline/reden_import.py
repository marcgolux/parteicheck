"""Reden aus dem Chamberblietchen (Compte rendu, data.public.lu, CC0) importieren.

Lädt pro Sitzungsperiode das Gesamt-PDF, zerlegt es in Wortmeldungen (Redner, Partei, Datum, Seite),
ordnet sie über Stichworte den Themen zu und schreibt pro Thema kurze Auszüge nach
src/site/data/reden/<thema>.json. Der Volltext wird nicht gespeichert.

Aufruf: python pipeline/reden_import.py [ausgabeordner] [--von 2004]
Braucht pdftotext (poppler-utils).
"""
import json, re, sys, os, subprocess, tempfile, urllib.request, collections, pathlib, datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else ROOT / 'src/site/data/reden'
VON = int(sys.argv[sys.argv.index('--von') + 1]) if '--von' in sys.argv else 2004
DATASET = 'chamberblietchen-globalise-par-session-legislative'
STAMM = json.load(open(ROOT / 'src/data/stammdaten.json', encoding='utf-8'))
PRO_PARTEI_JAHR = 6          # höchstens so viele Auszüge pro Thema, Partei und Jahr
MIN_TREFFER = 3              # so viele Stichwort-Treffer braucht eine Rede für ein Thema
AUSZUG = 420                 # Zeichen pro Auszug

PARTEI_MAP = {'csv': 'csv', 'dp': 'dp', 'lsap': 'lsap', 'adr': 'adr', 'déi gréng': 'greng', 'dei greng': 'greng',
              'déi lénk': 'lenk', 'dei lenk': 'lenk', 'piraten': 'piraten', 'fokus': 'fokus'}
MON = {m: i + 1 for i, m in enumerate('janvier février mars avril mai juin juillet août septembre octobre novembre décembre'.split())}
DATE = re.compile(r'\b(lundi|mardi|mercredi|jeudi|vendredi|samedi)\s*,?\s+(\d{1,2})(?:er|re)?\s+'
                  r'(janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)\s+(\d{4})(?!\s*p\.\s*\d)', re.I)
PARTEI = r'CSV|DP|LSAP|ADR|[Dd]éi [Gg]réng|[Dd]éi [Ll]énk|Piraten|Fokus'
NAME = r"[A-ZÉÈÀÄÖÜÇ][\w’'\-]+(?:\s+(?:de\s+|da\s+|van\s+|épouse\s+)?[A-ZÉÈÀÄÖÜÇ][\w’'\-]+){1,4}"
SPK = re.compile(r"(?:(?<=\s)|^)(M\.|Mme)\s+(?P<name>" + NAME + r")\s*(?:\((?P<p>" + PARTEI +
                 r")\)\s*)?(?:,\s*(?P<rolle>[^|.]{2,160}?))?\s*(?P<end>\.\s?[-–—]|\||\.(?=[^\W\d_]))\s?")


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'parteicheck-import'}), timeout=600) as r:
        return r.read()


def ressourcen():
    d = json.loads(get(f'https://data.public.lu/api/1/datasets/{DATASET}/'))
    best = {}
    for r in d['resources']:
        fn = r['url'].rsplit('/', 1)[-1]
        m = re.match(r'(\d{4})-(\d{4})\.pdf$', fn)
        if not m or int(m.group(2)) < VON:
            continue
        if fn not in best or r['last_modified'] > best[fn]['last_modified']:
            best[fn] = r
    return [(fn[:-4], r['url'], r['last_modified']) for fn, r in sorted(best.items())]


def norm_text(page):
    page = page.replace('­\n', '').replace('­', '')
    page = re.sub(r'(?<=[a-zàâäéèêëïîôöüûç])-\n(?=[a-zàâäéèêëïîôöüûç])', '', page)
    page = re.sub(r'\s*\n\s*', ' ', page)
    page = re.sub(r'\bS[ÉE]ANCE \d+\b|\bSéance \d+\b|La Chambre des Députés, Luxembourg', ' ', page)
    return page


ZWISCHEN = re.compile(r'(?:Une voix|Plusieurs voix|Des voix|Quelques voix)\.\s?[-–]\s?[^.!?]{0,80}[.!?]|\b(?:yw|ms|ls)\s*$')
FRAGEN = re.compile(r'Question\s+(?:n°\s*)?\d{3,5}\b|Réponse\s+(?:commune\s+)?(?:de|du)\s+(?:M\.|Mme|Monsieur|Madame)', re.I)
KOPF = re.compile(r'\b(?:LUNDI|MARDI|MERCREDI|JEUDI|VENDREDI|SAMEDI),? \d{1,2}(?:ER)? [A-ZÉÛ]+ \d{4}\b')


def zerlegen(txt, session):
    jahre = {int(y) for y in session.split('-')}
    jahre |= set(range(min(jahre), max(jahre) + 1))
    out, cur, datum = [], None, None
    for pn, page in enumerate(txt.split('\f'), 1):
        s = norm_text(page)
        if FRAGEN.search(s):          # schriftliche Fragen/Antworten, keine Reden
            cur = None
            continue
        ev = [(m.start(), 'd', m) for m in DATE.finditer(s)] + [(m.start(), 's', m) for m in SPK.finditer(s)]
        pos = 0
        for _, typ, m in sorted(ev, key=lambda e: e[0]):
            if typ == 'd':
                y = int(m.group(4))
                if y in jahre:
                    datum = f'{y:04d}-{MON[m.group(3).lower()]:02d}-{int(m.group(2)):02d}'
                continue
            if m.start() < pos:
                continue
            if m.group('end').strip() == '.' and not (m.group('p') or m.group('rolle')):
                continue
            if re.search(r'\b(?:de|du|par|à|von|vum|vun)\s*$', s[max(0, m.start() - 6):m.start()]):
                continue
            if cur:
                cur['text'].append(s[pos:m.start()])
            cur = {'datum': datum, 'seite': pn, 'name': re.sub(r'\s+', ' ', m.group('name')).strip(),
                   'partei': PARTEI_MAP.get((m.group('p') or '').lower()), 'rolle': re.sub(r'\s+', ' ', m.group('rolle') or '').strip(),
                   'text': []}
            out.append(cur)
            pos = m.end()
        if cur:
            cur['text'].append(s[pos:])
    for r in out:
        r['text'] = re.sub(r'\s+', ' ', DATE.sub(' ', ZWISCHEN.sub(' ', KOPF.sub(' ', ' '.join(r['text']))))).strip()
    return out


def muster(worte):
    return re.compile(r'(?<![\w])(' + '|'.join(re.escape(w) for w in sorted(worte, key=len, reverse=True)) + ')', re.I)


THEMEN = [(t['id'], muster(t['stichworte_rede'])) for t in STAMM['themen'] if t.get('stichworte_rede')]


def auszug(text, pat):
    """Fenster von ca. AUSZUG Zeichen mit den meisten Treffern, an Satzgrenzen ausgerichtet."""
    saetze = re.split(r'(?<=[.!?])\s+', text)
    best, bi = -1, 0
    for i in range(len(saetze)):
        win, n = '', 0
        for s in saetze[i:]:
            if len(win) + len(s) > AUSZUG and win:
                break
            win += (' ' if win else '') + s
        n = len(pat.findall(win))
        if n > best:
            best, bi = n, i
    win = ''
    for s in saetze[bi:]:
        if len(win) + len(s) > AUSZUG and win:
            break
        win += (' ' if win else '') + s
    if len(win) > AUSZUG + 80:
        win = win[:AUSZUG].rsplit(' ', 1)[0] + ' …'
    return ('… ' if bi else '') + win


def begruendungen(reden, url_of):
    """Redeauszüge der Herausgeber-Partei zu Thesen, deren Begründung noch fehlt (thesen.json: piraten_offen).
    Gesucht wird in Wortmeldungen bis 3 Tage vor der Abstimmung bis zum Abstimmungstag, die die Dossiernummer
    oder mindestens 2 Stichworte der These enthalten."""
    pfad = ROOT / 'src/site/data/kompass/thesen.json'
    if not pfad.exists():
        return {}
    partei = STAMM.get('herausgeber', 'piraten')
    out = {}
    for t in json.load(open(pfad, encoding='utf-8'))['thesen']:
        if not t.get('piraten_offen') or not t.get('rede_stichworte'):
            continue
        pat = muster(t['rede_stichworte'])
        nummern = [w for w in t['rede_stichworte'] if w.isdigit()]
        tage = set()
        for a in t['abstimmungen']:
            d = datetime.date.fromisoformat(a['datum'])
            tage |= {(d - datetime.timedelta(days=i)).isoformat() for i in range(4)}
        treffer = []
        for r in reden:
            if r['partei'] != partei or r['datum'] not in tage or len(r['text']) < 300:
                continue
            if r['rolle'].lower().startswith(('président', 'presidente', 'présidente')):
                continue
            n = len(pat.findall(r['text']))
            if n >= 2 or any(x in r['text'] for x in nummern):
                treffer.append((n, r))
        treffer.sort(key=lambda x: -x[0])
        if treffer:
            out[t['id']] = [{'datum': r['datum'], 'name': r['name'], 'partei': r['partei'], 'session': r['session'],
                             'seite': r['seite'], 'auszug': auszug(r['text'], pat),
                             'pdf': url_of[r['session']] + f"#page={r['seite']}"} for _, r in treffer[:2]]
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    reden, quellen = [], []
    for session, url, stand in ressourcen():
        with tempfile.TemporaryDirectory() as tmp:
            pdf = os.path.join(tmp, 'cr.pdf')
            open(pdf, 'wb').write(get(url))
            subprocess.run(['pdftotext', pdf, os.path.join(tmp, 'cr.txt')], check=True)
            txt = open(os.path.join(tmp, 'cr.txt'), encoding='utf-8', errors='replace').read()
        rs = zerlegen(txt, session)
        for r in rs:
            r['session'] = session
        quellen.append({'session': session, 'url': url, 'stand': stand, 'wortmeldungen': len(rs)})
        print(session, len(rs), 'Wortmeldungen', sum(1 for r in rs if r['partei']), 'mit Partei', flush=True)
        reden += rs
    # Partei für Minister und Präsidenten aus anderen Wortmeldungen derselben Person ergänzen
    pmap = collections.defaultdict(collections.Counter)
    for r in reden:
        if r['partei']:
            pmap[r['name']][r['partei']] += 1
    json.dump({n: c.most_common(1)[0][0] for n, c in sorted(pmap.items())}, open(OUT / 'personen.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    for r in reden:
        if not r['partei'] and pmap.get(r['name']):
            r['partei'] = pmap[r['name']].most_common(1)[0][0]
    # Redestatistik je Person und Jahr (alle Wortmeldungen ab 200 Zeichen, ohne Sitzungsleitung): Anzahl und Wörter
    stat = collections.defaultdict(lambda: {'partei': '', 'j': collections.Counter(), 'w': collections.Counter()})
    for r in reden:
        if not r['datum'] or len(r['text']) < 200 or r['rolle'].lower().startswith(('président', 'presidente', 'présidente')):
            continue
        s = stat[r['name']]
        s['partei'] = s['partei'] or r['partei'] or ''
        s['j'][r['datum'][:4]] += 1
        s['w'][r['datum'][:4]] += len(r['text'].split())
    json.dump({'stand': datetime.date.today().isoformat(), 'regel': 'Wortmeldungen ab 200 Zeichen, ohne Sitzungsleitung',
               'personen': {n: {'partei': s['partei'], 'j': dict(sorted(s['j'].items())), 'w': dict(sorted(s['w'].items()))} for n, s in sorted(stat.items())}},
              open(OUT / 'statistik.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('Redestatistik:', len(stat), 'Personen', flush=True)
    themen = collections.defaultdict(list)
    for r in reden:
        if not r['partei'] or not r['datum'] or len(r['text']) < 400 or r['rolle'].lower().startswith(('président', 'presidente', 'présidente')):
            continue
        for tid, pat in THEMEN:
            n = len(pat.findall(r['text']))
            if n >= MIN_TREFFER:
                themen[tid].append({'datum': r['datum'], 'name': r['name'], 'partei': r['partei'], 'rolle': r['rolle'],
                                    'session': r['session'], 'seite': r['seite'], 'treffer': n,
                                    'dichte': round(n * 1000 / len(r['text']), 2), 'auszug': auszug(r['text'], pat)})
    url_of = {q['session']: q['url'] for q in quellen}
    meta = {'stand': datetime.date.today().isoformat(), 'quellen': quellen, 'themen': {}}
    for tid, lst in themen.items():
        grp = collections.defaultdict(list)
        for x in lst:
            grp[(x['partei'], x['datum'][:4])].append(x)
        keep = []
        for k, v in grp.items():
            v.sort(key=lambda x: (-x['dichte'], -x['treffer']))
            keep += v[:PRO_PARTEI_JAHR]
        keep.sort(key=lambda x: x['datum'], reverse=True)
        for x in keep:
            x['pdf'] = url_of[x['session']] + f"#page={x['seite']}"
        json.dump(keep, open(OUT / f'{tid}.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
        meta['themen'][tid] = {'treffer': len(lst), 'auszuege': len(keep)}
        print(tid, len(lst), '->', len(keep), flush=True)
    bg = begruendungen(reden, url_of)
    json.dump(bg, open(OUT / 'begruendungen.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('Begründungen gefunden für', sorted(bg), flush=True)
    json.dump(meta, open(OUT / 'meta.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
