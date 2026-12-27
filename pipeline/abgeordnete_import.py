"""Profile aller Abgeordneten seit 1999 (Fragen ab 1995) (chd.lu Open Data, CC0, plus öffentliche Profilseiten chd.lu/fr/deputy/<id>).

Schreibt nach <out>/:
  abgeordnete.json      Übersicht: je Person Name, Parteien, Legislaturen, Kennzahlen
  abg/<slug>.json       Profil: Mandate, Partei-/Fraktionswechsel, Ämter (Regierung, Chamber), je Legislatur
                        Abstimmungen, Präsenz, QP, Motionen, Reden; Finanzen (Erklärungen finanzieller Interessen,
                        Berufe und andere Mandate laut chd.lu)

Datenschutz: keine Adressen, Telefonnummern, E-Mails; vom Geburtsdatum nur das Jahr.
chd.lu robots.txt erlaubt /*/deputy/* und /*/deputies; Agenda, Sitzungen, Debatten werden nicht abgerufen.
Aufruf: python pipeline/abgeordnete_import.py <out>   (wird auch von import_chd.py aufgerufen)
"""
import collections, csv, datetime, difflib, html, io, json, pathlib, re, sys, time, unicodedata, urllib.request

csv.field_size_limit(10**8)
ROOT = pathlib.Path(__file__).resolve().parent.parent
API = 'https://data.public.lu/api/1/datasets/{}/'
CHD = 'https://www.chd.lu'
UA = {'User-Agent': 'parteicheck-import'}
WAHL = [('1994-1999', '1994-06-12'), ('1999-2004', '1999-06-13'), ('2004-2009', '2004-06-13'), ('2009-2013', '2009-06-07'), ('2013-2018', '2013-10-20'),
        ('2018-2023', '2018-10-14'), ('2023-2028', '2023-10-08')]
PARTY = {'csv': 'csv', 'dp': 'dp', 'lsap': 'lsap', 'adr': 'adr', 'dei greng': 'greng', 'dei lenk': 'lenk', 'piraten': 'piraten',
         'fokus': 'fokus', 'kpl': 'kpl', 'liberte - fraiheet !': 'fraiheet', 'liberte - fraiheet': 'fraiheet'}
GRUPPE = {'chretien-social': 'csv', 'democratique': 'dp', 'socialiste': 'lsap', 'adr': 'adr', 'greng': 'greng', 'lenk': 'lenk',
          'piraten': 'piraten', 'fokus': 'fokus'}


def norm(s):
    return ' '.join(unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
                    .replace('"', ' ').replace("'", ' ').replace('-', ' ').replace('’', ' ').split())


def pid(s):
    n = norm(s).replace('sensibilite politique', '').replace('groupe politique', '').strip()
    if not n:
        return ''
    if n in PARTY:
        return PARTY[n]
    if 'independ' in n or 'non inscrit' in n or 'fraktionslos' in n:
        return 'unabh'
    for k, v in GRUPPE.items():
        if k in n:
            return v
    return PARTY.get(n.split()[0], '')


def get(url, timeout=120, versuche=3):
    for i in range(versuche):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except Exception as e:
            if i == versuche - 1:
                raise
            print('  erneut:', url[:90], repr(e)[:80]); time.sleep(10 * (i + 1))


def dec(b):
    try:
        return b.decode('utf-8-sig')
    except UnicodeDecodeError:
        return b.decode('cp1252', errors='replace')


def latest_csv(slug):
    res = json.loads(get(API.format(slug)))['resources']
    r = sorted([x for x in res if x['format'] == 'csv'], key=lambda x: x['last_modified'])[-1]
    return list(csv.DictReader(io.StringIO(dec(get(r['url']))))), {'url': r['url'], 'stand': r['last_modified']}


def iso(s):
    s = (s or '').strip()
    for f in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M:%S.%f', '%d/%m/%Y', '%Y-%m-%d', '%d/%m/%Y %H:%M:%S'):
        try:
            return datetime.datetime.strptime(s[:26], f).date().isoformat()
        except ValueError:
            pass
    m = re.match(r'(\d{4}-\d\d-\d\d)', s)
    return m.group(1) if m else ''


def leg_of(d):
    cur = None
    for lid, start in WAHL:
        if d and d >= start:
            cur = lid
    return cur


def slug(name):
    return re.sub(r'[^a-z0-9]+', '-', norm(name)).strip('-')


# ---------------------------------------------------------------- Personen-Register
class Reg:
    """Ordnet Namensvarianten (Vorname Nachname / Nachname Vorname, Schreibfehler) einer Person zu."""

    def __init__(self):
        self.p = {}          # key -> person
        self.alias = {}      # norm-Variante -> key
        self.miss = set()    # Namen ohne unscharfen Treffer (Zwischenspeicher)

    def add(self, first, last, **kw):
        name = f'{first.strip()} {last.strip()}'.strip()
        k = self.find(name) or self.find(f'{last} {first}')
        if not k:
            k = slug(name)
            self.p[k] = {'name': name, 'vorname': first.strip(), 'nachname': last.strip()}
        for v in (f'{first} {last}', f'{last} {first}'):
            self.alias.setdefault(norm(v), k)
        self.miss.clear()
        for a, b in kw.items():
            if b and not self.p[k].get(a):
                self.p[k][a] = b
        return k

    def find(self, name, fuzzy=False):
        n = norm(re.sub(r'^(Monsieur|Madame|M\.|Mme)\s+', '', name or ''))
        if not n:
            return None
        if n in self.alias:
            return self.alias[n]
        parts = n.split()
        if len(parts) > 1:
            r = ' '.join(parts[1:] + parts[:1])
            if r in self.alias:
                return self.alias[r]
        if fuzzy:
            if n in self.miss:
                return None
            m = difflib.get_close_matches(n, list(self.alias.keys()), n=1, cutoff=0.88)
            if m:
                self.alias[n] = self.alias[m[0]]
                return self.alias[m[0]]
            # Doppelnamen (z. B. „Nancy Arendt“ / „Nancy Kemp-Arendt“): alle Teile des kürzeren Namens im längeren, eindeutig
            t = set(parts)
            ks = {k for a, k in self.alias.items() if len(min(t, set(a.split()), key=len)) >= 2 and (t <= set(a.split()) or set(a.split()) <= t)}
            if len(ks) == 1:
                self.alias[n] = ks.pop()
                return self.alias[n]
            self.miss.add(n)
        return None


# ---------------------------------------------------------------- chd.lu-Profilseiten
def _txt(s):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', s or '')).split())


def _section(page, n):
    m = re.search(rf'id="scrollspy-section-{n}"(.*?)(?=id="scrollspy-section-{n + 1}"|<footer|$)', page, re.S)
    return m.group(1) if m else ''


def _timeline(part):
    out = []
    for li in re.findall(r'<li class="chd-timelineCurriculum__item[^"]*">(.*?)</li>', part, re.S):
        z = re.search(r'chd-timelineCurriculum__itemTitle[^>]*>(.*?)</div>', li, re.S)
        p = re.search(r'<p[^>]*>(.*?)</p>', li, re.S)
        out.append([_txt(z.group(1)) if z else '', _txt(p.group(1)) if p else ''])
    return out


def _tab(sec, ident):
    m = re.search(rf'id="{ident}"(.*?)(?=<div class="chd-tabs__pane|$)', sec, re.S)
    return _timeline(m.group(1)) if m else []


def chd_profil(cid):
    page = dec(get(f'{CHD}/fr/deputy/{cid}', timeout=25, versuche=2))
    h1 = re.search(r'<h1[^>]*>(.*?)</h1>', page, re.S)
    grp = re.search(r'<a href="/fr/group/\d+"[^>]*>(.*?)</a>', page, re.S)
    circ = re.search(r'>\s*(Circonscription [A-Z][a-zé]+)\s*<', page)
    s1, s3, s4, s5 = (_section(page, n) for n in (1, 3, 4, 5))
    dekl = []
    for block in re.split(r'<h3[^>]*>', s3)[1:]:
        art = _txt(block.split('</h3>')[0])
        kind = 'prise_en_charge' if 'prise en charge' in art.lower() else 'interets'
        for item in re.split(r'<li class="chd-accordion__item">', block):
            leg = re.search(r'Législature\s*(\d{4}-\d{4})', item)
            for href, t in re.findall(r'<a [^>]*?href="(https://wdocs-pub\.chd\.lu/[^"]+)"[^>]*>(.*?)</a>', item, re.S):
                d = re.search(r'(\d\d/\d\d/\d{4})', _txt(t))
                dekl.append({'art': kind, 'leg': leg.group(1) if leg else '', 'titel': _txt(t), 'datum': iso(d.group(1)) if d else '', 'url': href})
    geb = re.search(r'Né\(e\) le \d\d/\d\d/(\d{4})(?: à ([^<]+?))?\s*<', s4)
    return {'chd_id': str(cid), 'name': _txt(h1.group(1)) if h1 else '', 'gruppe': _txt(grp.group(1)) if grp else '',
            'wahlbezirk': circ.group(1) if circ else '', 'jahrgang': geb.group(1) if geb else '',
            'chambre_aktuell': _tab(s1, 'fonctions-chambre-actuelles'), 'chambre_frueher': _tab(s1, 'fonctions-chambre-passees'),
            'nebentaetigkeiten_aktuell': _tab(s5, 'fonctions-autres-actuelles'), 'nebentaetigkeiten_frueher': _tab(s5, 'fonctions-autres-passees'),
            'erklaerungen': dekl}


def chd_profile(cache):
    """Alle aktuellen Abgeordneten von chd.lu/fr/deputies; bei Fehler bleibt der letzte Stand (cache) erhalten."""
    try:
        page = dec(get(f'{CHD}/fr/deputies', timeout=25, versuche=2))
        ids = list(dict.fromkeys(re.findall(r'href="/fr/deputy/(\d+)"', page)))
    except Exception as e:
        print('chd.lu nicht erreichbar, nehme letzten Stand:', repr(e)[:200])
        return cache, False
    out = dict(cache); fehler = 0; t0 = time.time()
    for cid in ids:
        if fehler >= 3 or time.time() - t0 > 600:
            print('chd.lu-Profile abgebrochen, Rest bleibt auf letztem Stand'); break
        try:
            out[cid] = chd_profil(cid); out[cid]['abgerufen'] = datetime.date.today().isoformat(); fehler = 0
        except Exception as e:
            fehler += 1; print('Profil', cid, 'fehlgeschlagen:', repr(e)[:120])
        time.sleep(0.7)
    for cid in out:
        out[cid]['aktiv'] = cid in ids
    return out, True


def periode(z):
    """'24/10/2023 - aujourd'hui' -> ('2023-10-24', '')"""
    parts = [x.strip() for x in re.split(r'\s+-\s+|-$', z.replace('Jusque', ' - ')) if x is not None]
    conv = lambda s: iso(s) or (s if re.fullmatch(r'\d{4}', s or '') else ('' if 'aujourd' in (s or '') else (iso('01/' + s) if re.fullmatch(r'\d\d/\d{4}', s or '') else '')))
    von = conv(parts[0]) if parts else ''
    bis = conv(parts[1]) if len(parts) > 1 else ''
    if z.strip().startswith('Jusque'):
        von, bis = '', conv(z.replace('Jusque', '').strip())
    return von, bis


REG_RX = re.compile(r"^(Premier [Mm]inistre|Vice-Premier [Mm]inistre|Ministre(?: déléguée?)?|Secrétaire d'[ÉE]tat)\b(.*)$")


def regierungsaemter(prof):
    out = []
    for z, t in prof.get('nebentaetigkeiten_frueher', []) + prof.get('nebentaetigkeiten_aktuell', []):
        m = REG_RX.match(t)
        if not m or t.endswith('- Gouvernement') or 'Gouvernement' == t.split(' - ')[-1]:
            continue
        von, bis = periode(z)
        teile = t.split(' - ')
        ressort = teile[-1] if len(teile) > 1 else ''
        if len(teile) > 2:   # "Ministre - Ministère des Sports - des Sports" -> "Ministère des Sports"
            kurz = re.sub(r"^(du|de la|de l'|des|de|à la|à l'|au|aux|à)\s*", '', teile[-1]).strip()
            if norm(kurz) and norm(kurz) in norm(teile[1]):
                ressort = teile[1]
        out.append({'amt': teile[0], 'ressort': ressort, 'von': von, 'bis': bis})
    seen, res = set(), []
    for a in sorted(out, key=lambda x: x['von']):
        k = (a['amt'], a['ressort'], a['von'])
        if k not in seen:
            seen.add(k); res.append(a)
    return res


# ---------------------------------------------------------------- Hauptlauf
def run(out):
    t_start = time.time()
    log = lambda m: print(f'  [{time.time() - t_start:6.0f}s] {m}', flush=True)
    out = pathlib.Path(out); out.mkdir(parents=True, exist_ok=True)
    (out / 'abg').mkdir(exist_ok=True)
    meta = {}
    R = Reg()
    mandate = collections.defaultdict(list)

    # Aktive Abgeordnete (105) und frühere (106, ab 1999)
    akt, meta['aktive'] = latest_csv('liste-des-deputes-actifs')
    for r in akt:
        k = R.add(r['pph_prenom'], r['pph_nom'], jahrgang=(r.get('pph_date_naissance') or '')[:4],
                  wahlbezirk=(r.get('derniere_circonscription') or '').strip())
        R.p[k]['aktiv'] = True
        mandate[k].append({'von': iso(r['date_debut_depute']), 'bis': '', 'partei': pid(r['rattachement_abrv']),
                           'gruppe': (r['rattachement_abrv'] or '').strip(), 'typ': (r.get('rattachement_type') or '').strip()})
    log('aktive geladen')
    alt, meta['fruehere'] = latest_csv('liste-des-anciens-deputes')
    for r in alt:
        bis = iso(r['END_DATE'])
        if bis and bis < '1994-06-12':
            continue
        k = R.add(r['FIRSTNAME'], r['NAME'], jahrgang=iso(r.get('BIRTH_DATE'))[:4])
        mandate[k].append({'von': iso(r['START_DATE']), 'bis': bis, 'partei': pid(r.get('POLITICAL_PARTY') or r.get('POLITICAL_GROUP')),
                           'gruppe': (r.get('POLITICAL_GROUP') or '').strip(), 'typ': ''})

    # Abstimmungen (109): Einzelstimmen (Beginn steht in meta['votes']['von'])
    log('fruehere geladen')
    vr, meta['votes'] = latest_csv('liste-des-votes-en-seances-plenieres')
    VAL = {'oui': 'j', 'non': 'n', 'abstention': 'e'}
    stimmen = {}                          # (dt, vote) -> {key: (partei, r)}
    werte = collections.Counter()
    zugehoerig = collections.defaultdict(list)   # key -> [(datum, partei)]
    for r in vr:
        if r.get('vote_type') == 'Not Found':
            continue
        name = f"{r['firstname']} {r['lastname']}"
        k = R.find(name) or R.find(name, fuzzy=True) or R.add(r['firstname'], r['lastname'])
        p = pid(r['rattachement_abrv']); werte[r['vote_result'].strip()] += 1
        stimmen.setdefault((r['meeting_date'], r['vote_name'].strip()), {})[k] = (p, VAL.get(norm(r['vote_result']), 'a'))
        zugehoerig[k].append((r['meeting_date'][:10], p))
    log('Stimmen geladen')
    meta['stimmwerte'] = dict(werte)
    meta['votes']['von'] = min((d for d, _ in stimmen), default='')[:10]
    # Namentliche Abstimmungen vor/neben 109 aus dem Chamberblietchen (src/data/stimmen_archiv.json, siehe stimmen_archiv.py):
    # nur Tage, für die 109 keine Stimmen hat. Abwesend nur bei Abstimmungen, deren Namenslisten genau zum Ergebnissatz passen.
    archiv_info = {}            # (dt, vn) -> [projet_nr, datum_genau, pruefung]
    try:
        sa = json.load(open(ROOT / 'src' / 'data' / 'stimmen_archiv.json', encoding='utf-8'))
        tage109 = {d[:10] for d, _ in stimmen}
        nk = {}
        for i, n in enumerate(sa['namen']):
            nk[i] = R.find(n) or R.find(n, fuzzy=True)

        def partei_am(k, d):
            ms = [m for m in mandate.get(k, []) if m['partei']]
            for m in ms:
                if (m['von'] or '0') <= d <= (m['bis'] or '9999'):
                    return m['partei']
            return min(ms, key=lambda m: abs(int((m['von'] or d)[:4]) - int(d[:4])))['partei'] if ms else ''

        GEG = {'loi': 'Projet de loi', 'amendement': 'Amendement', 'motion': 'Motion', 'resolution': 'Résolution', 'ordre_du_jour': "Ordre du jour"}
        zaehl = collections.Counter(); n_arch = 0
        for dt, genau, sess, sea, typ, nr, pruef, lst in sa['stimmen']:
            if not dt or dt in tage109:
                continue
            vn = GEG.get(typ, typ) + (f' {nr}' if typ == 'loi' and nr else f' (projet de loi {nr})' if nr else '')
            zaehl[(dt, vn)] += 1
            if zaehl[(dt, vn)] > 1:
                vn += f' [{zaehl[(dt, vn)]}]'
            s = {}
            for r, ix in lst.items():
                for i in ix:
                    k = nk.get(i)
                    if k and k not in s:
                        s[k] = (partei_am(k, dt), r)
            if len(s) < 3:
                continue
            if pruef == 2:
                for k, ms in mandate.items():
                    if k not in s and any((m['von'] or '9') <= dt <= (m['bis'] or '9999') for m in ms if not m.get('bis_geschaetzt')):
                        s[k] = (partei_am(k, dt), 'a')
                if len(s) > 60:
                    s = {k: v for k, v in s.items() if v[1] != 'a'}
            stimmen[(dt, vn)] = s
            archiv_info[(dt, vn)] = [nr, genau, pruef]
            for k, (p, r) in s.items():
                if r != 'a' and p:
                    zugehoerig[k].append((dt, p))
            n_arch += 1
        meta['votes_archiv'] = {'von': min((d for d, _ in archiv_info), default=''), 'bis': max((d for d, _ in archiv_info), default=''),
                                'anzahl': n_arch, 'quelle': sa.get('quelle', '')}
        log(f'Abstimmungsarchiv: {n_arch} Abstimmungen')
    except Exception as e:
        print('Abstimmungsarchiv übersprungen:', repr(e)[:160])
    # Namentliche Abstimmungen nach dem letzten 109-Tag aus den Comptes rendus (data/chd/cro_stimmen.json, siehe cro_stimmen.py;
    # 109 endet am 15.07.2026). Kein „abwesend“: die Listen nennen nur Abstimmende.
    try:
        import cro_stimmen
        cs = json.load(open(out / 'cro_stimmen.json', encoding='utf-8'))
        bis109 = max((d[:10] for d, vn in stimmen if (d, vn) not in archiv_info), default='9999')
        n_cro = 0; zaehl = collections.Counter()
        for url, ls in cs.get('hefte', {}).items():
            for v in ls:
                dt = v.get('datum') or ''
                if v.get('pruef', -1) < 0 or dt <= bis109:
                    continue
                vn = cro_stimmen.als_abstimmung(v, lambda n: '')['code']
                zaehl[(dt, vn)] += 1
                if zaehl[(dt, vn)] > 1:
                    vn += f' [{zaehl[(dt, vn)]}]'
                s = {}
                for r in 'jne':
                    for n in v[r]:
                        k = R.find(n) or R.find(n, fuzzy=True)
                        if k and k not in s:
                            ms = [m for m in mandate.get(k, []) if m['partei']]
                            s[k] = (next((m['partei'] for m in ms if (m['von'] or '0') <= dt <= (m['bis'] or '9999')), ms[-1]['partei'] if ms else ''), r)
                if len(s) < 3 or (dt, vn) in stimmen:
                    continue
                stimmen[(dt, vn)] = s
                archiv_info[(dt, vn)] = [v.get('nr') or '', True, v['pruef']]
                for k, (p, r) in s.items():
                    if p:
                        zugehoerig[k].append((dt, p))
                n_cro += 1
        meta['votes_cro'] = {'von': min((d for d, vn in archiv_info if d > bis109), default=''), 'anzahl': n_cro}
        log(f'Abstimmungen aus Comptes rendus: {n_cro}')
    except FileNotFoundError:
        pass
    except Exception as e:
        print('CRO-Abstimmungen übersprungen:', repr(e)[:160])
    votes_leg = collections.defaultdict(list)
    for (dt, vn) in sorted(stimmen):
        votes_leg[leg_of(dt[:10])].append((dt, vn))

    # Präsenz (107, 07/2019–03/2025)
    pr, meta['praesenz'] = latest_csv('liste-des-presences-en-seances-publiques')
    praes = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for r in pr:
        d = iso(r['MEETING_DATE'])
        k = R.find(f"{r['FIRSTNAME']} {r['NAME']}") or R.find(f"{r['FIRSTNAME']} {r['NAME']}", fuzzy=True) or R.add(r['FIRSTNAME'], r['NAME'])
        praes[k][leg_of(d)][r['MEETING_PRESENCE'].strip()] += 1
        praes[k]['_jahr_' + d[:4]][r['MEETING_PRESENCE'].strip()] += 1
        if pid(r['POLITICAL_PARTY']):
            zugehoerig[k].append((d, pid(r['POLITICAL_PARTY'])))

    log('Praesenz geladen')
    # Organe, Kommissionen, Delegationen (104)
    try:
        org, meta['organe'] = latest_csv('liste-organes-commissions-et-delegations')
    except Exception as e:
        print('Organe übersprungen:', e); org = []
    organe = collections.defaultdict(list)
    for r in org:
        k = R.find(f"{r['pph_prenom']} {r['pph_nom']}") or R.find(f"{r['pph_prenom']} {r['pph_nom']}", fuzzy=True)
        if not k:
            continue
        von, bis = iso(r['rol_date_debut']), iso(r['rol_date_fin'])
        if bis and bis < '1994-06-12':
            continue
        organe[k].append({'typ': r['grp_type_nom'].strip(), 'organ': ' '.join(r['grp_titre'].split()), 'rolle': r['rol_intitule'].strip(),
                          'zusatz': ' '.join((r.get('rol_volet') or '').split())[:160], 'von': von, 'bis': bis,
                          'url': f"{CHD}/fr/commission/{r['grp_id'].strip()}" if r['grp_id'].strip().isdigit() and 'ommission' in r['grp_type_nom'] else ''})

    log('Organe geladen')
    # chd.lu-Profilseiten (Finanzen, Berufe, Regierungsämter)
    cache_f = out / 'abg_chd.json'
    cache = json.load(open(cache_f, encoding='utf-8')) if cache_f.exists() else {}
    chdp, frisch = chd_profile(cache)
    json.dump(chdp, open(cache_f, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    meta['chd_profile'] = {'anzahl': len(chdp), 'frisch': frisch, 'stand': datetime.date.today().isoformat() if frisch else (max((x.get('abgerufen', '') for x in chdp.values()), default=''))}
    try:
        import finanzen_extrakt
        # nur die neueste Interessen-Erklärung je Person und Legislatur (die Seite zeigt nur diese) + alle Kostenübernahmen
        rev = lambda e: (e.get('datum', ''), int((re.search(r'rev(\d+)', e['url']) or [0, 0])[1]))
        wahl = {}
        for cid, x in chdp.items():
            for e in x.get('erklaerungen', []):
                key = (cid, e['leg']) if e['art'] != 'prise_en_charge' else e['url']
                if key not in wahl or rev(e) > rev(wahl[key]):
                    wahl[key] = e
        fin = finanzen_extrakt.auszug(out, list(wahl.values()))
    except Exception as e:
        print('Finanzauszug übersprungen:', repr(e)[:160]); fin = {}
    log('Finanzauszug')
    chd_of = {}
    for cid, x in sorted(chdp.items(), key=lambda kv: not kv[1].get('aktiv')):
        k = R.find(x['name']) or R.find(x['name'], fuzzy=True)
        if not k and x.get('aktiv') and x.get('name'):
            # neu nachgerückt, noch nicht in der Open-Data-Liste
            vn, _, nn = x['name'].partition(' ')
            k = R.add(vn, nn, jahrgang=x.get('jahrgang', ''), wahlbezirk=x.get('wahlbezirk', ''))
        if k and k not in chd_of:
            chd_of[k] = x
    # chd.lu ist maßgeblich: „aktuell“ nur, wer heute auf chd.lu/fr/deputies steht (die Open-Data-Liste hinkt bei Rotationen nach);
    # Mandatszeiten aus den „Député“-Einträgen des chd.lu-Lebenslaufs
    if sum(1 for x in chdp.values() if x.get('aktiv')) >= 50:
        chd_akt = {k for k, x in chd_of.items() if x.get('aktiv')}
        for k in R.p:
            R.p[k]['aktiv'] = k in chd_akt
        for k, x in chd_of.items():
            perioden = sorted({periode(z) for z, t in x.get('chambre_aktuell', []) + x.get('chambre_frueher', []) if t.strip() == 'Député'})
            if not perioden and x.get('aktiv'):
                von = min((periode(z)[0] for z, t in x.get('chambre_aktuell', []) if periode(z)[0]), default='')
                perioden = [(von, '')] if von else []
            if not perioden:
                continue
            alt = mandate[k]
            def partei_in(von, bis):
                pk = [pp for d, pp in zugehoerig.get(k, []) if von <= d <= (bis or '9999') and pp]
                if pk:
                    return collections.Counter(pk).most_common(1)[0][0]
                m = next((m for m in alt if m['partei'] and (m['von'] or '0') <= (bis or '9999') and (m['bis'] or '9999') >= von), None)
                return m['partei'] if m else pid(x.get('gruppe', ''))
            start = perioden[0][0]
            mandate[k] = [m for m in alt if (m['bis'] or '9999') < start] + \
                         [{'von': v, 'bis': b, 'partei': partei_in(v, b), 'quelle': 'chd.lu'} for v, b in perioden]
        # in der Open-Data-Liste noch als aktiv geführt, auf chd.lu nicht mehr: offenes Mandat mit letzter Aktivität schließen
        for k, ms in mandate.items():
            if not R.p.get(k, {}).get('aktiv'):
                for m in ms:
                    if not m['bis']:
                        letzt = max((d for d, _ in zugehoerig.get(k, []) if d >= (m['von'] or '')), default=m['von'])
                        # Nachfolger derselben Partei, der danach angefangen hat → Ende am Vortag
                        nach = min((mm['von'] for kk in chd_akt for mm in mandate[kk] if mm.get('quelle') == 'chd.lu' and not mm['bis']
                                    and mm['partei'] == m['partei'] and mm['von'] > letzt), default='')
                        m['bis'] = (datetime.date.fromisoformat(nach) - datetime.timedelta(days=1)).isoformat() if nach else letzt
                        m['bis_geschaetzt'] = True

    log('chd-Profile fertig')
    # QP, Motionen (vom Import davor geschrieben), Reden (src/site/data/reden)
    lade = lambda n: json.load(open(out / n, encoding='utf-8')) if (out / n).exists() else []
    fragen = lade('fragen.json') + lade('fragen_archiv.json')
    qp = collections.defaultdict(list)
    for q in fragen:
        q['legislatur'] = leg_of(q['datum'])
        for a in q['autoren']:
            k = R.find(a) or R.find(a, fuzzy=True)
            if k:
                qp[k].append(q)
    mots = lade('motionen.json') + lade('motionen_archiv.json')
    mo = collections.defaultdict(list)
    for m in mots:
        for a in re.split(r',\s*(?=Monsieur|Madame)', m['autoren']):
            if a.startswith(('Monsieur', 'Madame')):
                k = R.find(a) or R.find(a, fuzzy=True)
                if k:
                    mo[k].append(m)
    # Gesetzesprojekte und -vorschläge (112, ab 1965) nach Autor: Vorschläge als Abgeordnete(r), Projekte als Regierungsmitglied
    gesetze = collections.defaultdict(list)
    gtitel = {}
    try:
        lr, meta['gesetze'] = latest_csv('liste-des-projets-et-propositions-de-lois')
        for r in lr:
            gtitel[(r.get('LAW_NUMBER') or '').strip()] = ' '.join((r.get('LAW_TITLE') or '').split())[:300]
            dep = iso(r.get('LAW_DEPOSIT_DATE', '')[:10]) or r.get('LAW_DEPOSIT_DATE', '')[:10]
            if not dep or dep < '1994-06-12':
                continue
            for a in re.split(r';|,\s*(?=Monsieur|Madame|M\.|Mme)', r.get('LAW_AUTHORS') or ''):
                a = a.split(',')[0].strip()
                k = (R.find(a) or R.find(a, fuzzy=True)) if a else None
                if k:
                    gesetze[k].append([dep, (r.get('LAW_NUMBER') or '').strip(), (r.get('LAW_TYPE') or '').strip(),
                                       ' '.join((r.get('LAW_TITLE') or '').split())[:300], (r.get('LAW_STATUS') or '').strip()])
    except Exception as e:
        print('Gesetze übersprungen:', repr(e)[:160])
    # Wortmeldungen im Plenum (108, 2013–2024): je Sitzung und Tagesordnungspunkt einmal
    wort = collections.defaultdict(dict)
    try:
        ir, meta['wortmeldungen'] = latest_csv('liste-des-interventions-en-seances-plenieres')
        for r in ir:
            d = iso(r.get('MEETING_DATE', '')[:10]) or r.get('MEETING_DATE', '')[:10]
            k = R.find(f"{r.get('FIRSTNAME', '')} {r.get('NAME', '')}") or R.find(f"{r.get('FIRSTNAME', '')} {r.get('NAME', '')}", fuzzy=True)
            if not k or not d:
                continue
            thema = ' '.join((r.get('AGENDA_ITEM') or r.get('EVENT_TITLE') or '').split())[:240]
            wort[k].setdefault((d, thema), [d, thema, ' '.join((r.get('RUBRIQUE') or '').split())[:80]])
        if ir:
            meta['wortmeldungen']['von'] = min(x[0] for v in wort.values() for x in v.values())
            meta['wortmeldungen']['bis'] = max(x[0] for v in wort.values() for x in v.values())
    except Exception as e:
        print('Wortmeldungen übersprungen:', repr(e)[:160])
    reden = collections.defaultdict(list)
    rd = ROOT / 'src/site/data/reden'
    for f in sorted(rd.glob('*.json')) if rd.exists() else []:
        if f.stem in ('meta', 'personen', 'statistik', 'begruendungen'):
            continue
        for x in json.load(open(f, encoding='utf-8')):
            k = R.find(x['name']) or R.find(x['name'], fuzzy=True)
            if k:
                reden[k].append((f.stem, x))
    # Redestatistik (reden_import.py, alle Wortmeldungen im Plenum ab 2004 aus dem Chamberblietchen): je Jahr [Anzahl, Wörter]
    reden_jahr = collections.defaultdict(dict)
    try:
        for n, s in json.load(open(rd / 'statistik.json', encoding='utf-8')).get('personen', {}).items():
            k = R.find(n) or R.find(n, fuzzy=True)
            if k:
                for y, c in s.get('j', {}).items():
                    a0 = reden_jahr[k].get(y, [0, 0])
                    reden_jahr[k][y] = [a0[0] + c, a0[1] + s.get('w', {}).get(y, 0)]
    except Exception as e:
        print('Redestatistik übersprungen:', repr(e)[:120])

    log('QP/Motionen/Reden zugeordnet')
    # Welche schriftlichen Fragen haben einen Volltext (qp_texte.py)? Nur dann zeigt die Seite den Knopf „Text“.
    qp_volltext = {}
    for f in (out / 'qp_text').glob('*-*.json'):
        try:
            for nr, x in json.load(open(f, encoding='utf-8')).items():
                qp_volltext[(f.stem.split('-')[0], nr)] = x.get('d', '')
        except Exception:
            pass
    # Etat des travaux (etat_travaux.py, Dossiers ab 12/2018): Stand je Dossier, Berichterstatter („J.Elvinger“ = Initiale.Nachname)
    dossiers = {}
    try:
        dossiers = json.load(open(out / 'dossiers.json', encoding='utf-8')).get('dossiers', {})
    except Exception:
        pass
    kurz = collections.defaultdict(set)
    for k, P in R.p.items():
        for nn in {P.get('nachname', ''), P.get('nachname', '').split('-')[-1]}:
            if P.get('vorname') and nn:
                kurz[(norm(P['vorname'])[:1], norm(nn))].add(k)
    def kurz_find(s, datum):
        m = re.match(r'\s*([A-Za-zÀ-ÿ])[A-Za-zÀ-ÿ]*\.\s*(.+)', s or '')
        if not m:
            return None
        ks = kurz.get((norm(m.group(1))[:1], norm(m.group(2))), set())
        if len(ks) > 1:   # gleiche Initiale und Name: nur wer zum Datum ein Mandat hatte
            ks = {k for k in ks if any(x['von'] <= datum <= (x['bis'] or '9999') for x in mandate.get(k, []))}
        return next(iter(ks)) if len(ks) == 1 else None
    berichte = collections.defaultdict(list)
    for nr, x in dossiers.items():
        for s in x.get('rapporteure', []):
            k = kurz_find(s, x.get('rapp1') or x.get('depot', ''))
            if k:
                berichte[k].append([x.get('rapp1') or x.get('depot', ''), nr, x.get('art', ''), x.get('titel', ''), x.get('stand', ''), x.get('vote1', ''), x.get('jo', '')])
    log(f"Berichterstatter: {sum(len(v) for v in berichte.values())} Zuordnungen, {len(berichte)} Personen")
    # ---------- Profile zusammensetzen
    index = []
    keys = [k for k in R.p if mandate.get(k) or any(k in s for s in stimmen.values()) or praes.get(k)]
    for k in keys:
        P = R.p[k]; cp = chd_of.get(k, {})
        # Parteizugehörigkeit über die Zeit: Mandate + Abstimmungen + Präsenz
        punkte = sorted([(m['von'], m['partei']) for m in mandate[k] if m['von'] and m['partei']] + zugehoerig.get(k, []))
        seg = []
        for d, p in punkte:
            if not p:
                continue
            if seg and seg[-1]['partei'] == p:
                seg[-1]['bis'] = max(seg[-1]['bis'], d)
            else:
                seg.append({'partei': p, 'von': d, 'bis': d})
        # kurze Ausreißer (Datenfehler, < 3 Punkte und < 30 Tage zwischen gleichen Nachbarn) glätten
        i = 1
        while i < len(seg) - 1:
            if seg[i - 1]['partei'] == seg[i + 1]['partei'] and seg[i]['von'] == seg[i]['bis']:
                seg[i - 1]['bis'] = seg[i + 1]['bis']; del seg[i:i + 2]
            else:
                i += 1
        wechsel = [{'datum': b['von'], 'von': a['partei'], 'zu': b['partei']} for a, b in zip(seg, seg[1:])]
        # frühere Mandate aktiver Abgeordneter fehlen in beiden Listen: aus Abstimmungen/Präsenz je Legislatur ableiten
        for lid, start in WAHL:
            ende = next((s for l2, s in WAHL if s > start), '9999')
            if any((m['von'] or '0') < ende and (m['bis'] or '9999') >= start for m in mandate[k]):
                continue
            pk = sorted(x for x in zugehoerig.get(k, []) if start <= x[0] < ende)
            if pk:
                mandate[k].append({'von': pk[0][0], 'bis': pk[-1][0], 'partei': pk[-1][1], 'abgeleitet': True})
        legs = collections.OrderedDict()
        for lid, _ in WAHL:
            legs[lid] = {}
        for m in mandate[k]:
            for lid, start in WAHL:
                ende = next((s for l2, s in WAHL if s > start), '9999')
                if (m['von'] or '0') < ende and (m['bis'] or '9999') >= start:
                    legs[lid].setdefault('mandat', []).append({'von': m['von'], 'bis': m['bis'], 'partei': m['partei']})
        # Abstimmungen je Legislatur, mit Abweichung von der Mehrheit der eigenen Fraktion
        liste = []
        for lid, vl in votes_leg.items():
            c = collections.Counter(); abw = 0; moeglich = 0
            for dt, vn in vl:
                s = stimmen[(dt, vn)]
                if k not in s:
                    continue
                p, r = s[k]; moeglich += 1; c[r] += 1
                fr = collections.Counter(rr for kk, (pp, rr) in s.items() if pp == p and rr != 'a')
                linie = fr.most_common(1)[0][0] if fr else ''
                ab = 1 if (r != 'a' and linie and r != linie and fr[linie] > fr[r]) else 0
                abw += ab
                ai = archiv_info.get((dt, vn))
                liste.append([dt[:10], vn, r, linie, ab] + ([gtitel.get(ai[0], ''), 'cb' + ('' if ai[1] else '~')] if ai else []))
            if moeglich:
                legs[lid]['abstimmungen'] = {'ja': c['j'], 'nein': c['n'], 'enthaltung': c['e'], 'abwesend': c['a'], 'gesamt': moeglich, 'abweichend': abw,
                                            'zeitraum': [vl[0][0][:10], vl[-1][0][:10]]}
        for lid in legs:
            pz = praes.get(k, {}).get(lid)
            if pz:
                legs[lid]['praesenz'] = dict(pz)
            q = [x for x in qp.get(k, []) if x.get('legislatur') == lid]
            if q:
                legs[lid]['qp'] = len(q)
            m = [x for x in mo.get(k, []) if leg_of(x['depot']) == lid]
            if m:
                legs[lid]['motionen'] = len(m)
            r = [x for t, x in reden.get(k, []) if leg_of(x['datum']) == lid]
            if r:
                legs[lid]['reden'] = len(r)
            g = [x for x in gesetze.get(k, []) if leg_of(x[0]) == lid]
            if g:
                legs[lid]['gesetze'] = len(g)
            b = [x for x in berichte.get(k, []) if leg_of(x[0]) == lid]
            if b:
                legs[lid]['berichte'] = len(b)
            w = [x for x in wort.get(k, {}).values() if leg_of(x[0]) == lid]
            if w:
                legs[lid]['wortmeldungen'] = len(w)
            o = [x for x in organe.get(k, []) if (x['von'] and leg_of(x['von']) == lid)]
            if o:
                legs[lid]['organe'] = len(o)
        # eine Legislatur zählt nur mit Mandat oder eigener parlamentarischer Tätigkeit (Organe und Regierungsprojekte allein nicht)
        legs = {l: v for l, v in legs.items() if set(v) - {'organe', 'gesetze', 'berichte'}}
        if not legs:
            continue
        reg = regierungsaemter(cp)
        aktiv = bool(P.get('aktiv'))
        partei_jetzt = seg[-1]['partei'] if seg else (mandate[k][0]['partei'] if mandate[k] else '')
        jahr_praes = {y[6:]: dict(c) for y, c in praes.get(k, {}).items() if str(y).startswith('_jahr_')}
        prof = {
            'id': k, 'name': P['name'], 'vorname': P['vorname'], 'nachname': P['nachname'], 'aktiv': aktiv, 'partei': partei_jetzt,
            'jahrgang': cp.get('jahrgang') or P.get('jahrgang', ''), 'wahlbezirk': cp.get('wahlbezirk') or P.get('wahlbezirk', ''),
            'chd_id': cp.get('chd_id', ''), 'chd_url': f"{CHD}/fr/deputy/{cp['chd_id']}" if cp.get('chd_id') else '',
            'mandate': sorted(mandate[k], key=lambda m: m['von']), 'parteien': seg, 'wechsel': wechsel,
            'regierung': reg, 'organe': sorted(organe.get(k, []), key=lambda x: (x['von'], x['organ']), reverse=True),
            'legislaturen': legs, 'praesenz_jahr': dict(sorted(jahr_praes.items())),
            'abstimmungen': sorted(liste, reverse=True),
            'fragen': [[q['nr'], q['datum'], q['typ'], q['titel'], q['an'], q['antwort'], q.get('leg', '') if q['typ'] == 'schriftlich' and qp_volltext.get((q.get('leg', ''), q['nr'])) == q['datum'] else ''] for q in qp.get(k, [])],
            'motionen': [[m['depot'], m['typ'], m['untertyp'], m['titel'], m['status'], m['autoren']] for m in sorted(mo.get(k, []), key=lambda m: m['depot'], reverse=True)],
            'gesetze': [g + [dossiers.get(g[1], {}).get('stand', ''), dossiers.get(g[1], {}).get('vote1', ''), dossiers.get(g[1], {}).get('jo', '')] for g in sorted(gesetze.get(k, []), reverse=True)],
            'berichte': sorted(berichte.get(k, []), reverse=True),
            'wortmeldungen': sorted(wort.get(k, {}).values(), reverse=True),
            'reden': [[x['datum'], t, x['auszug'][:420], x['pdf']] for t, x in sorted(reden.get(k, []), key=lambda r: r[1]['datum'], reverse=True)],
            'reden_jahr': dict(sorted(reden_jahr.get(k, {}).items())),
            'finanzen': {'erklaerungen': [dict(e, auszug={k2: v for k2, v in fin[e['url']].items() if not k2.startswith('_')}) if e['url'] in fin else e for e in cp.get('erklaerungen', [])], 'taetigkeiten_aktuell': cp.get('nebentaetigkeiten_aktuell', []),
                         'taetigkeiten_frueher': cp.get('nebentaetigkeiten_frueher', []), 'abgerufen': cp.get('abgerufen', '')},
        }
        json.dump(prof, open(out / 'abg' / f'{k}.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
        summe = lambda f: sum(v.get(f, 0) for v in legs.values())
        ab = [v['abstimmungen'] for v in legs.values() if 'abstimmungen' in v]
        pz = collections.Counter(); [pz.update(v.get('praesenz', {})) for v in legs.values()]
        index.append({'id': k, 'name': P['name'], 'nachname': P['nachname'], 'aktiv': aktiv, 'partei': partei_jetzt,
                      'parteien': list(dict.fromkeys(s['partei'] for s in seg)), 'legs': list(legs), 'wahlbezirk': prof['wahlbezirk'],
                      'regierung': bool(reg), 'wechsel': len(wechsel), 'qp': len(prof['fragen']), 'motionen': len(prof['motionen']), 'reden': len(prof['reden']),
                      'gesetze': len(prof['gesetze']), 'wortmeldungen': len(prof['wortmeldungen']), 'berichte': len(prof['berichte']),
                      'abst': [sum(a['gesamt'] - a['abwesend'] for a in ab), sum(a['gesamt'] for a in ab), sum(a['abweichend'] for a in ab)] if ab else None,
                      'praesenz': [pz.get('PRESENT', 0), sum(pz.values())] if pz else None,
                      'erklaerungen': len(prof['finanzen']['erklaerungen'])})
    log('Profile geschrieben')
    alt_files = {p.stem for p in (out / 'abg').glob('*.json')} - {x['id'] for x in index}
    for s in alt_files:
        (out / 'abg' / f'{s}.json').unlink()
    index.sort(key=lambda x: (not x['aktiv'], norm(x['nachname'])))
    json.dump({'stand': datetime.date.today().isoformat(), 'quellen': meta, 'personen': index},
              open(out / 'abgeordnete.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(len(index), 'Abgeordnetenprofile,', sum(1 for x in index if x['aktiv']), 'aktiv,', len(chd_of), 'mit chd.lu-Profil, Stimmwerte', dict(werte))


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'data/chd')
