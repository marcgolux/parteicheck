"""Presserevue-Archiv: python3 pipeline/presse_archiv.py <site-ordner> [--minuten N] [--nur <medium>] [--test]

Baut die Presserevue rückwirkend auf, gebündelt nach Regierungsperioden. Quelle sind die öffentlichen
Sitemaps der Medien (Eintrag 'archiv' in src/data/presse_quellen.json). Ablauf je Medium:
  1. Teil-Sitemaps vom neuesten zum ältesten Stand durchgehen (nur Link und Datum).
  2. Vorfilter am sprechenden Link (Partei, Name eines Abgeordneten, kommunalpolitischer Begriff).
  3. Nur für diese Kandidaten den <head> der Artikelseite lesen (Titel, Datum, Anriss), mit der Pause aus
     robots.txt (Crawl-delay), und dieselbe Zuordnung wie im laufenden Import anwenden (presse_import.zuordnen).
Gespeichert werden nur Titel, Datum, Quelle und Link. Jeder Lauf arbeitet eine begrenzte Zeit und macht
beim nächsten Lauf dort weiter (Zustand in data/presse/archiv/intern.json).

Ausgabe: <site>/data/presse/archiv/index.json (Perioden mit Zahlen) und <site>/data/presse/archiv/<periode>.json
"""
import json, re, sys, time, gzip, datetime, threading, urllib.parse, urllib.request
import presse_import as PI

ARCHIV = PI.SITE / 'data/presse/archiv'
MINUTEN = float(sys.argv[sys.argv.index('--minuten') + 1]) if '--minuten' in sys.argv else 10
ENDE = time.time() + MINUTEN * 60
TEST = PI.TEST
NUR = sys.argv[sys.argv.index('--nur') + 1] if '--nur' in sys.argv else None     # nur ein Medium (Test)

# Regierungsperioden: Beginn = Vereidigung der Regierung (Legislaturen aus stammdaten.json: Parteien, Premier)
PERIODEN = [('2004-2009', '2004-07-31'), ('2009-2013', '2009-07-23'), ('2013-2018', '2013-12-04'),
            ('2018-2023', '2018-12-05'), ('2023-2028', '2023-11-17')]
START = PERIODEN[0][1]
PRE = {'piraten', 'pirat', 'pirate', 'pirates', 'piratepartei', 'piratenpartei', 'csv', 'pcs', 'csj', 'lsap', 'posl', 'jsl', 'dp',
       'jdl', 'adr', 'adrenalin', 'greng', 'gruenen', 'verts', 'lenk', 'gauche', 'kpl', 'jcl', 'fokus', 'konservativ', 'konservativen',
       'conservateurs', 'chamber', 'chambre', 'deputeiert', 'deputeierten', 'depute', 'deputee', 'deputes', 'abgeordnete',
       'abgeordneter', 'abgeordneten', 'mp', 'mps', 'parteien', 'partei', 'parti', 'partis', 'party', 'parties',
       'gemengerot', 'gemeinderat', 'gemengerat', 'communal', 'communale', 'communales', 'schaffen', 'schoffen', 'schaffenrot',
       'echevin', 'echevins', 'bourgmestre', 'buergermeeschter', 'burgermeister', 'buergermeisterin', 'mayor', 'councillor',
       'opposition', 'gemengewalen', 'gemeindewahlen', 'kommunalwahlen', 'koalitioun', 'koalition', 'coalition'}


def periode(d):
    pid = None
    for p, von in PERIODEN:
        if d >= von:
            pid = p
    return pid


def schluessel(u):
    """Reihenfolge der Teil-Sitemaps: Zahlen im Namen (Jahr, Monat, Tag oder laufende Nummer)."""
    z = tuple(int(x) for x in re.findall(r'\d+', urllib.parse.urlparse(u).path + '?' + urllib.parse.urlparse(u).query))
    return z or (1,)


def holen(u, n=60_000_000):
    """Sitemap laden, auch gzip-komprimiert (.xml.gz)."""
    if not u.endswith('.gz'):
        return PI.get(u, n)
    req = urllib.request.Request(u, headers={'User-Agent': PI.UA, 'Accept': '*/*'})
    with urllib.request.urlopen(req, timeout=40) as r:
        b = r.read(n)
    return (gzip.decompress(b) if b[:2] == b'\x1f\x8b' else b).decode('utf-8', 'replace')


def teilsitemaps(cfg):
    out = []
    for idx in cfg['index']:
        root = PI.xml(holen(idx, 40_000_000))
        if PI.lname(root) != 'sitemapindex':      # einzelne Sitemap mit allen Artikeln (z. B. News-Sitemap)
            out.append(idx); continue
        for s in root:
            loc = PI.child(s, 'loc')
            if loc is not None and re.search(cfg.get('muster', '.'), loc.text.strip()):
                out.append(loc.text.strip())
    if not out:
        out = list(cfg['index'])
    return sorted(dict.fromkeys(out), key=schluessel, reverse=True)


def eintraege(u):
    root = PI.xml(holen(u))
    out = []
    for s in root:
        loc = PI.child(s, 'loc')
        if loc is None:
            continue
        d = ''
        for c in s.iter():
            if PI.lname(c) in ('publication_date', 'lastmod') and c.text and not d:
                d = c.text.strip()[:10]
        out.append((loc.text.strip(), d))
    return sorted(set(out), key=lambda x: (x[1], x[0]), reverse=True)     # neueste zuerst


class Medium(threading.Thread):
    def __init__(self, q, zustand, personen, gemeinden, namen, bekannt, seit):
        super().__init__(daemon=True)
        self.q, self.cfg = q, q['archiv']
        self.z = zustand.setdefault(q['id'], {'fertig': [], 'pos': {}, 'geprueft': 0, 'treffer': 0})
        self.personen, self.gemeinden, self.namen, self.bekannt, self.seit = personen, gemeinden, namen, bekannt, seit
        self.pause = max(q.get('pause', 1), self.cfg.get('pause', 1))
        self.neu, self.fehler, self.log = [], [], []

    def vorfilter(self, u):
        pfad = urllib.parse.unquote(urllib.parse.urlparse(u).path)
        w = set(re.findall(r'[a-z0-9]+', PI.norm(pfad)))
        return bool(w & PRE or w & self.namen)

    def run(self):
        try:
            subs = teilsitemaps(self.cfg)
        except Exception as e:
            self.fehler.append(f'Index: {e}'); return
        for sm in subs:
            if sm in self.z['fertig']:
                continue
            if time.time() > ENDE:
                return
            try:
                es = eintraege(sm)
            except Exception as e:
                self.fehler.append(f'{sm}: {e}'); time.sleep(self.pause); continue
            time.sleep(self.pause)
            # Merker: zuletzt bearbeiteter Eintrag (Datum, Link); neue Einträge oben verschieben ihn nicht
            pos = tuple(self.z['pos'].get(sm, ('9999', '')))
            for u, d in es:
                if (d, u) >= pos:
                    continue
                if time.time() > ENDE:
                    return
                self.z['pos'][sm] = [d, u]
                if d and d < START:
                    break
                if u in self.bekannt or not self.vorfilter(u):
                    continue
                if self.cfg.get('nur') and not re.search(self.cfg['nur'], u):
                    continue
                try:
                    a = {'u': u, 'd': None, 'x': ''}
                    a['t'], a['x'], a['d'] = PI.seitenkopf(u)
                    self.z['geprueft'] += 1
                except Exception as e:
                    self.fehler.append(f'{u}: {str(e)[:80]}')
                    time.sleep(self.pause); continue
                time.sleep(self.pause)
                ds = a['d'].astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M') if a['d'] else (d + 'T00:00' if d else '')
                if not a['t'] or not ds or ds[:10] < START or ds[:10] >= self.seit:
                    continue
                a['t'] = re.sub(self.cfg.get('titel_weg', r'$^'), '', a['t']).strip()
                rein, p, ab, g = PI.zuordnen(a, self.personen, self.gemeinden)
                if not rein:
                    continue
                x = {'id': PI.kurzhash(u)[:12], 'q': self.q['id'], 't': a['t'][:300], 'u': u, 'd': ds,
                     'l': self.cfg.get('sprache', self.q.get('sprache', '')), 'p': p, 'a': ab, 'g': g}
                if a['_j']:
                    x['j'] = a['_j']
                if self.q.get('paywall') == 'ja':
                    x['pw'] = True          # Kategorie (frei/Abo) steht im Archiv nicht zur Verfügung
                self.neu.append(x); self.z['treffer'] += 1
                if TEST:
                    self.log.append(f'   {ds} {a["t"][:80]} {p} {ab} {g}')
            # fertig; Neues danach kommt über den laufenden Import (presse_import.py)
            self.z['pos'].pop(sm, None)
            self.z['fertig'].append(sm)


def qp_abgleich(bestand):
    """Parlamentarische Anfragen zu Archivartikeln (presse_import.passende_fragen, strenger als live: mindestens zwei
    gemeinsame seltene Wörter, ein einzelnes Wort reicht im Archiv nicht). idf je Legislatur, Presse-Seltenheit über alle Titel."""
    import bisect, math
    f = PI.SITE / 'data/chd/fragen.json'
    if not f.exists():
        return
    je = {}
    for x in json.loads(f.read_text(encoding='utf-8')):
        if x.get('legislatur'):
            je.setdefault(x['legislatur'], []).append(x)
    idx = {}
    for leg, fr in je.items():
        df = {}
        for x in fr:
            x['_w'] = set(PI.worte(x['titel']))
            for w in x['_w']:
                df[w] = df.get(w, 0) + 1
        fr.sort(key=lambda x: x['datum'])
        idx[leg] = (fr, [x['datum'] for x in fr], {w: math.log(len(fr) / n) for w, n in df.items()})
    pidf = PI.presse_idf([x['t'] for xs in bestand.values() for x in xs])
    n = 0
    for p, xs in bestand.items():
        if p not in idx:
            continue
        fr, tage, idf = idx[p]
        for x in xs:
            d = datetime.date.fromisoformat(x['d'][:10])
            lo = bisect.bisect_left(tage, (d - datetime.timedelta(days=10)).isoformat())
            hi = bisect.bisect_right(tage, (d + datetime.timedelta(days=45)).isoformat())
            fq = PI.passende_fragen(x, fr[lo:hi], idf, pidf, einzelwort=False) if x['q'] != 'chd' else []
            if fq:
                x['qp'] = fq; x['pq'] = sorted({pp for q in fq for pp in q['p']} - set(x['p'])); n += 1
            else:
                x.pop('qp', None); x.pop('pq', None)
    PI.log(f'Archiv: {n} Artikel mit passender Anfrage')


def main():
    Q = json.loads((PI.ROOT / 'src/data/presse_quellen.json').read_text(encoding='utf-8'))
    stamm = {l['id']: l for l in json.loads((PI.ROOT / 'src/data/stammdaten.json').read_text(encoding='utf-8'))['legislaturen']}
    ARCHIV.mkdir(parents=True, exist_ok=True)
    fi = ARCHIV / 'intern.json'
    zustand = json.loads(fi.read_text(encoding='utf-8')) if fi.exists() else {}
    dateien = {p: ARCHIV / f'{p}.json' for p, _ in PERIODEN}
    bestand = {p: (json.loads(f.read_text(encoding='utf-8'))['artikel'] if f.exists() else []) for p, f in dateien.items()}
    bekannt = {x['u'] for xs in bestand.values() for x in xs}
    lauf = PI.OUT
    seit = json.loads(lauf.read_text(encoding='utf-8')).get('gelesen_seit', '9999') if lauf.exists() else '9999'
    personen, gemeinden = PI.lade_personen(), PI.lade_gemeinden()
    ab = json.loads((PI.SITE / 'data/chd/abgeordnete.json').read_text(encoding='utf-8'))['personen'] if (PI.SITE / 'data/chd/abgeordnete.json').exists() else []
    namen = {w for p in ab for w in re.findall(r'[a-z0-9]+', PI.norm(p.get('nachname') or p['name'].split()[-1])) if len(w) >= 4}
    mf = PI.ROOT / 'src/data/minister.json'
    if mf.exists():
        namen |= {w for m in json.loads(mf.read_text(encoding='utf-8'))['minister'] for w in re.findall(r'[a-z0-9]+', PI.norm(m['name'].split(' ', 1)[1])) if len(w) >= 4}
    for xs in bestand.values():          # Bestand mit erweiterten Personenlisten (z. B. Minister) ergänzen
        for x in xs:
            PI.nachzuordnen(x, personen, gemeinden)
    qp_abgleich(bestand)
    ms = [Medium(q, zustand, personen, gemeinden, namen, bekannt, seit) for q in Q['quellen'] if q.get('archiv') and (NUR is None or q['id'] == NUR)]
    PI.log(f'Archiv: {len(ms)} Medien, {len(bekannt)} Artikel bisher, {len(namen)} Namen im Vorfilter, Laufzeit {MINUTEN} min')
    for m in ms:
        m.start()
    for m in ms:
        m.join(max(1, ENDE - time.time() + 90))
    neu = 0
    for m in ms:
        for x in m.neu:
            p = periode(x['d'][:10])
            if p:
                bestand[p].append(x); neu += 1
        PI.log(f'{m.q["id"]:12} geprüft {m.z["geprueft"]:6}  Treffer {m.z["treffer"]:5}  fertige Teil-Sitemaps {len(m.z["fertig"]):4}'
               + (f'  FEHLER {m.fehler[:2]}' if m.fehler else ''))
        for l in m.log[:15]:
            PI.log(l)
    gn = json.loads((PI.ROOT / 'src/data/gemeinden_namen.json').read_text(encoding='utf-8'))['gemeinden']
    gnamen = {PI.slug(n[0]): [n[0], n[1] if len(n) > 1 else n[0]] for n in gn}
    idx = []
    for i, (p, von) in enumerate(PERIODEN):
        xs = sorted({x['u']: x for x in bestand[p]}.values(), key=lambda x: x['d'], reverse=True)
        bis = PERIODEN[i + 1][1] if i + 1 < len(PERIODEN) else None
        med = sorted({x['q'] for x in xs})
        l = stamm.get(p, {})
        idx.append({'id': p, 'von': von, 'bis': bis, 'regierung': l.get('regierung', []), 'premier': l.get('premier', ''),
                    'n': len(xs), 'medien': med, 'je_medium': {q: sum(1 for x in xs if x['q'] == q) for q in med}})
        if xs or dateien[p].exists():
            benutzt = {s for x in xs for s in x['g']}
            dateien[p].write_text(json.dumps({'periode': p, 'artikel': xs, 'gemeinden': {k: v for k, v in gnamen.items() if k in benutzt}},
                                             ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    alt = json.loads((ARCHIV / 'index.json').read_text(encoding='utf-8')) if (ARCHIV / 'index.json').exists() else {}
    if alt.get('perioden') != idx or not (ARCHIV / 'index.json').exists():
        (ARCHIV / 'index.json').write_text(json.dumps({'stand': PI.NOW.strftime('%Y-%m-%dT%H:%M'), 'perioden': idx},
                                                      ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    fi.write_text(json.dumps(zustand, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    PI.log(f'Archiv: {neu} neue Artikel; ' + ', '.join(f'{x["id"]}: {x["n"]}' for x in idx))


if __name__ == '__main__':
    main()
