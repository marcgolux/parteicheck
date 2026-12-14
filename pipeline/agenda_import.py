"""Chamber-Kalender für agenda.html: Sitzungen von Kommissionen, Bureau, Konferenz der Präsidenten, Delegationen.

Quelle: die öffentlichen iCal-Abos von chd.lu (/fr/icscalendar/<id>, „Réunions .ics“ auf jeder Kommissionsseite).
robots.txt von chd.lu verbietet /agenda, /meeting/, /seance/, /search… – diese Seiten werden NICHT gelesen.
Gelesen werden nur erlaubte Seiten (/fr/commissions, /fr/commission/<id>, /fr/delegations, /fr/delegation/<id>,
/fr/bureau, /fr/conference) und die dort verlinkten ICS-Dateien.

Die Feeds enthalten nur kommende Sitzungen. Jeder Lauf ergänzt deshalb das Archiv: einmal erfasste Sitzungen
bleiben gespeichert, auch wenn sie in der Vergangenheit liegen. Verschwindet eine künftige Sitzung aus dem Feed,
wird sie als „entfernt“ markiert (abgesagt oder verlegt), nicht gelöscht.

Plenarsitzungen bietet chd.lu nicht als Abo an. Vergangene Plenartage kommen aus den Abstimmungen
(data/chd/abstimmungen.json, Open Data 109), mit den dort abgestimmten Texten.

Aufruf: python3 pipeline/agenda_import.py <site-ordner>
Schreibt: <site>/data/agenda/index.json, <site>/data/agenda/<jahr>.json
"""
import json, re, sys, time, pathlib, datetime, html, urllib.request, collections

BASE = 'https://www.chd.lu'
UA = {'User-Agent': 'parteicheck-agenda (+https://parteicheck.lu)'}
PAUSE = 1.0                      # Sekunden zwischen Abrufen
# Organe ohne eigene Listenseite: Kalender „Chambre des Députés“ (bisher leer) und öffentliche Anhörungen (Petitionen)
EXTRA = {'133': 'plenum', '138': 'hearing'}
LISTEN = [('/fr/commissions', 'commission', 'kommission'), ('/fr/delegations', 'delegation', 'delegation')]
EINZEL = [('/fr/bureau', 'bureau'), ('/fr/conference', 'konferenz')]
VOTE = {'ja': 'j', 'nein': 'n', 'enthaltung': 'e'}


def get(path):
    time.sleep(PAUSE)
    with urllib.request.urlopen(urllib.request.Request(BASE + path, headers=UA), timeout=60) as r:
        b = r.read()
    return b.decode('utf-8', 'replace')


def text(s):
    s = re.sub(r'<br\s*/?>', ' ', s or '', flags=re.I)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', s)).split())


# ---------- Organe und Piraten-Mitglieder (nur erlaubte Seiten)
def organ_seite(path):
    """Name, ICS-Id und Abgeordnete mit Piraten-Bezug von einer Kommissions-/Delegationsseite."""
    h = get(path)
    name = text((re.search(r'<h1[^>]*>(.*?)</h1>', h, re.S) or [None, ''])[1])
    ics = re.search(r'icscalendar/(\d+)', h)
    pir = []
    # Rollenüberschriften (Président, Membres, Observateurs …) und Abgeordneten-Links der Reihe nach
    rolle = ''
    for m in re.finditer(r'<div[^>]*class="h6[^"]*"[^>]*>\s*([^<]{3,60}?)\s*</div>|<a[^>]+href="/fr/deputy/(\d+)"[^>]*>(.*?)</a>', h, re.S):
        if m.group(1):
            rolle = text(m.group(1))
            continue
        t = text(m.group(3))
        if 'Piraten' in t:
            nm = re.split(r'\s+(?:Groupe|Sensibilit)', t)[0].strip()
            half = len(nm) // 2       # Name steht im Link doppelt (Bild-alt + Text)
            if half and nm[:half].strip() == nm[half:].strip():
                nm = nm[:half].strip()
            zus = t.split('"Piraten"', 1)[1].strip() if '"Piraten"' in t else ''
            zus = re.sub(r'^Circonscription\s+\S+\s*', '', zus)
            if not any(p['id'] == m.group(2) for p in pir):
                pir.append({'id': m.group(2), 'name': nm, 'rolle': rolle, 'zusatz': zus[:120]})
    return name, (ics.group(1) if ics else None), pir


def organe():
    out = {}
    for liste, seg, art in LISTEN:
        try:
            h = get(liste)
        except Exception as e:
            print('Liste nicht lesbar:', liste, repr(e)); continue
        for oid in dict.fromkeys(re.findall(rf'href="/fr/{seg}/(\d+)"', h)):
            try:
                name, ics, pir = organ_seite(f'/fr/{seg}/{oid}')
            except Exception as e:
                print('Seite nicht lesbar:', seg, oid, repr(e)); continue
            out[ics or oid] = {'name': name, 'art': art, 'seite': f'{BASE}/fr/{seg}/{oid}', 'piraten': pir, 'ics': bool(ics)}
    for path, art in EINZEL:
        try:
            name, ics, pir = organ_seite(path)
        except Exception as e:
            print('Seite nicht lesbar:', path, repr(e)); continue
        if ics:
            out[ics] = {'name': name, 'art': art, 'seite': BASE + path, 'piraten': pir, 'ics': True}
    for oid, art in EXTRA.items():
        out.setdefault(oid, {'name': '', 'art': art, 'seite': '', 'piraten': [], 'ics': True})
    return out


# ---------- ICS
def ics_events(raw):
    raw = re.sub(r'\r?\n[ \t]', '', raw.replace('\r\n', '\n'))           # Zeilenfaltung (RFC 5545)
    cal = (re.search(r'^X-WR-CALNAME:(.*)$', raw, re.M) or [None, ''])[1].strip()
    evs = []
    for blk in re.findall(r'BEGIN:VEVENT\n(.*?)\nEND:VEVENT', raw, re.S):
        f = {}
        for line in blk.split('\n'):
            m = re.match(r'([A-Z-]+)((?:;[^:]*)?):(.*)', line)
            if m:
                f[m.group(1)] = (m.group(2), m.group(3))
        evs.append(f)
    return cal, evs


def unesc(v):
    return v.replace('\\n', '\n').replace('\\,', ',').replace('\\;', ';').replace('\\\\', '\\')


def zeit(v):
    m = re.match(r'(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d))?', v or '')
    if not m:
        return ''
    return f'{m[1]}-{m[2]}-{m[3]}' + (f'T{m[4]}:{m[5]}' if m[4] else '')


def punkte(f):
    alt = unesc(f.get('X-ALT-DESC', ('', ''))[1])
    if alt:
        items = [text(x) for x in re.findall(r'<li[^>]*>(.*?)</li>', alt, re.S)]
        if not items:
            items = [text(alt)]
    else:
        items = [x.strip(' -•\t') for x in unesc(f.get('DESCRIPTION', ('', ''))[1]).split('\n')]
    return [x[:700] for x in items if x][:40]


def jahr_datei(out, y):
    p = out / f'{y}.json'
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {'termine': []}


def plenartage(site):
    """Vergangene Plenartage aus den Abstimmungen (Open Data 109)."""
    p = site / 'data/chd/abstimmungen.json'
    if not p.exists():
        return {}
    tage = collections.OrderedDict()
    for v in json.loads(p.read_text(encoding='utf-8')):
        par = {}
        for pid, c in (v.get('parteien') or {}).items():
            c = {k: n for k, n in c.items() if k != 'abwesend'}
            if c:
                top = sorted(c.items(), key=lambda x: -x[1])
                par[pid] = VOTE.get(top[0][0], '?') if len(top) == 1 else 'g'      # g = gemischt
        tage.setdefault(v['datum'], []).append({'code': v['code'], 'titel': (v.get('titel') or '')[:300],
                                                'dossier': v.get('dossier', ''), 'erg': 'a' if v.get('ergebnis') == 'angenommen' else 'r', 'p': par})
    return tage


# ---------- Rückwirkend: Kommissionssitzungen 07/2019–07/2024 (Open Data 110) mit Piraten-Mitgliedern laut Open Data 104
API = 'https://data.public.lu/api/1/datasets/{}/'


def od_csv(slug):
    import csv, io
    d = json.loads(urllib.request.urlopen(urllib.request.Request(API.format(slug), headers=UA), timeout=120).read())
    r = sorted([x for x in d['resources'] if x['format'] == 'csv'], key=lambda x: x['last_modified'])[-1]
    b = urllib.request.urlopen(urllib.request.Request(r['url'], headers=UA), timeout=300).read()
    try:
        t = b.decode('utf-8-sig')
    except UnicodeDecodeError:
        t = b.decode('cp1252')
    return list(csv.DictReader(io.StringIO(t))), r['last_modified']


def od_art(s):
    s = s.lower()
    if 'conférence des présidents' in s: return 'konferenz'
    if re.search(r'\bbureau\b', s): return 'bureau'
    if 'délégation' in s: return 'delegation'
    if 'hearing' in s or 'débat public' in s or 'débat d\'orientation' in s: return 'hearing'
    return 'kommission'


def rueckwirkend(J, out, stand_alt):
    rows, stand = od_csv('liste-des-reunions-de-commissions')
    if stand == stand_alt:
        return ''
    mitgl, _ = od_csv('liste-organes-commissions-et-delegations')
    pir = collections.defaultdict(list)            # Gremientitel -> [(von, bis, name, rolle, volet)]
    for m in mitgl:
        if 'piraten' in (m.get('rattachement_abrv') or '').lower():
            pir[m['grp_titre'].strip()].append(((m['rol_date_debut'] or '')[:10], (m['rol_date_fin'] or 'null')[:10],
                                                f"{m['pph_prenom']} {m['pph_nom']}".strip(), m['rol_intitule'] or '', m['rol_volet'] or ''))
    titel = sorted({m['grp_titre'].strip() for m in mitgl}, key=len, reverse=True)
    n = 0
    for r in rows:
        m = re.match(r'(\d\d)/(\d\d)/(\d{4})\s+(\d\d):(\d\d)', r['MEETING_DATE'] or '')
        if not m:
            continue
        start = f'{m[3]}-{m[2]}-{m[1]}T{m[4]}:{m[5]}'; tag = start[:10]
        desc = ' '.join((r['MEETING_DESCRIPTION'] or r['MEETING_NAME'] or '').split())
        rest, gr = desc, []
        for t in titel:                         # Gremien im Beschreibungstext (längster Titel zuerst)
            if t and t in rest:
                gr.append(t); rest = rest.replace(t, ' ')
        pm = []
        for g in gr:
            for von, bis, name, rolle, volet in pir.get(g, []):
                if von <= tag and (bis in ('null', 'None', '') or bis >= tag) and name not in [p['name'] for p in pm]:
                    pm.append({'name': name, 'rolle': rolle, 'zusatz': volet})
        uid = 'od-' + start.replace(':', '').replace('-', '') + '-' + re.sub(r'\W+', '', r['MEETING_NAME'] or '')[:24]
        ev = {'id': uid, 'start': start, 'organe': [], 'art': od_art(desc), 'titel': re.sub(r'^Réunion (de la |du |des |de l\'|d\')?', '', desc)[:400],
              'kurz': (r['MEETING_NAME'] or '')[:60], 'quelle': 'od110', **({'pm': pm} if pm else {})}
        d = J.setdefault(start[:4], jahr_datei(out, start[:4]))
        d['termine'] = [t for t in d['termine'] if t['id'] != uid]
        d['termine'].append(ev); n += 1
    print(n, 'Kommissionssitzungen aus Open Data 110 (Stand', stand + ')')
    return stand


# ---------- Comptes rendus (Chamberblietchen): Plenarsitzungen mit Nummer, Uhrzeit und PDF (erlaubt: /fr/chamberblietchen, /fr/node/<id>)
CR_MAX = 150                      # neue Hefte je Lauf (Erstbefüllung verteilt sich auf mehrere Läufe)


def comptes_rendus(cr):
    """cr: {'gelesen': [node-ids], 'sitzungen': {datum: [{nr, zeit, pdf, heft}]}} – wird ergänzt."""
    try:
        h = get('/fr/chamberblietchen')
    except Exception as e:
        print('Chamberblietchen-Liste nicht lesbar:', repr(e)); return cr
    nodes = list(dict.fromkeys(re.findall(r'href="(?:https://www\.chd\.lu)?/fr/node/(\d+)"', h)))
    gelesen = set(cr.get('gelesen', [])); S = cr.setdefault('sitzungen', {}); n = 0
    for nid in nodes:
        if nid in gelesen or n >= CR_MAX:
            continue
        try:
            x = get(f'/fr/node/{nid}')
        except Exception as e:
            print('Heft nicht lesbar:', nid, repr(e)); continue
        n += 1; gelesen.add(nid)
        titel = text((re.search(r'<h1[^>]*>(.*?)</h1>', x, re.S) or [None, ''])[1])
        pdf = re.search(r'href="(/sites/default/files/[^"]+\.pdf)"', x)
        datum = {nr: f'{y}-{m}-{d}' for nr, d, m, y in re.findall(r'n°\s*(\d+)\s+du\s+(\d\d)/(\d\d)/(\d{4})', x)}
        zeit = dict(re.findall(r'S[ée]ance publique n°\s*(\d+)</div>\s*<div[^>]*>\s*(\d\d:\d\d)', x))
        for nr, d in datum.items():
            L = S.setdefault(d, [])
            L[:] = [s for s in L if s['nr'] != nr]
            L.append({'nr': nr, 'zeit': zeit.get(nr, ''), 'pdf': BASE + pdf.group(1) if pdf else '', 'heft': f'{BASE}/fr/node/{nid}', 'titel': titel[:120]})
    cr['gelesen'] = sorted(gelesen, key=int)
    print(n, 'neue Chamberblietchen gelesen,', len(S), 'Plenartage mit Compte rendu,', len([x for x in nodes if x not in gelesen]), 'offen')
    return cr


def run(site):
    site = pathlib.Path(site); out = site / 'data/agenda'; out.mkdir(parents=True, exist_ok=True)
    jetzt = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=1)))   # Näherung Luxemburg; nur fürs „künftig?“
    heute = jetzt.date().isoformat(); jetzt_s = jetzt.strftime('%Y-%m-%dT%H:%M')
    idx_p = out / 'index.json'
    idx_alt = json.loads(idx_p.read_text(encoding='utf-8')) if idx_p.exists() else {'organe': {}}
    org = organe()
    # Organe, die verschwunden sind (aufgelöste Kommissionen), für alte Termine behalten
    alle_org = dict(idx_alt.get('organe', {})); alle_org.update(org)

    neu = {}                         # uid -> Termin
    ok_feeds = 0
    for oid, o in org.items():
        if not o.get('ics'):
            continue
        try:
            cal, evs = ics_events(get(f'/fr/icscalendar/{oid}'))
        except Exception as e:
            print('ICS nicht lesbar:', oid, repr(e)); continue
        ok_feeds += 1
        if not o['name'] and cal:
            o['name'] = cal
        for f in evs:
            uid = f.get('UID', ('', ''))[1].strip()
            start = zeit(f.get('DTSTART', ('', ''))[1])
            if not uid or not start:
                continue
            t = neu.setdefault(uid, {'id': uid, 'start': start, 'ende': zeit(f.get('DTEND', ('', ''))[1]),
                                     'ort': text(unesc(f.get('LOCATION', ('', ''))[1]))[:200],
                                     'titel': text(unesc(f.get('SUMMARY', ('', ''))[1])).strip(' -')[:400],
                                     'punkte': punkte(f), 'organe': [], 'quelle': 'ics'})
            if oid not in t['organe']:
                t['organe'].append(oid)
    if ok_feeds == 0:
        print('Keine ICS-Datei lesbar – Archiv bleibt unverändert'); return

    # Archiv laden: alle Jahre, in denen künftige Termine liegen könnten, plus die Jahre der neuen Termine
    jahre = {t['start'][:4] for t in neu.values()} | {heute[:4], str(int(heute[:4]) + 1)}
    jahre |= {p.stem for p in out.glob('[0-9][0-9][0-9][0-9].json')}
    J = {y: jahr_datei(out, y) for y in jahre}
    alt = {}
    for y, d in J.items():
        for t in d['termine']:
            alt[t['id']] = (y, t)
    for uid, t in neu.items():
        a = alt.get(uid, (None, None))[1]
        t['erfasst'] = a.get('erfasst', heute) if a else heute
        t['gesehen'] = heute
        if a and a.get('start') != t['start']:
            t['verlegt_von'] = a['start']
        elif a and a.get('verlegt_von'):
            t['verlegt_von'] = a['verlegt_von']
        pm = [p for o in t['organe'] for p in org.get(o, {}).get('piraten', [])]
        pm = [{'name': p['name'], 'rolle': p['rolle'], 'zusatz': p['zusatz']} for i, p in enumerate(pm) if p['id'] not in [q['id'] for q in pm[:i]]]
        if pm:
            t['pm'] = pm
        if any('Piraten' in x for x in t['punkte'] + [t['titel']]):
            t['pir'] = 1
        if a:
            J[alt[uid][0]]['termine'].remove(a)
        J.setdefault(t['start'][:4], {'termine': []})['termine'].append(t)
    # künftige ICS-Termine, die nicht mehr im Feed stehen: als entfernt markieren
    for uid, (y, a) in alt.items():
        if uid in neu or a.get('quelle') != 'ics':
            continue
        if a['start'] >= jetzt_s and not a.get('weg'):
            a['weg'] = heute
    # Plenartage aus Abstimmungen (ersetzen frühere Fassung desselben Tages)
    pt = plenartage(site)
    crp = out / 'comptes_rendus.json'
    cr = comptes_rendus(json.loads(crp.read_text(encoding='utf-8')) if crp.exists() else {})
    crp.write_text(json.dumps(cr, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    for tag in sorted(set(pt) | set(cr.get('sitzungen', {}))):
        if tag < '2002':
            continue
        d = J.setdefault(tag[:4], jahr_datei(out, tag[:4]))
        d['termine'] = [t for t in d['termine'] if t['id'] != 'pl-' + tag]
        sz = sorted(cr.get('sitzungen', {}).get(tag, []), key=lambda s: s['zeit'] or '99')
        ev = {'id': 'pl-' + tag, 'start': tag + (f"T{sz[0]['zeit']}" if sz and sz[0]['zeit'] else ''), 'organe': ['plenum'],
              'quelle': 'abstimmungen' if tag in pt else 'cr'}
        if tag in pt:
            ev['abst'] = pt[tag]
        if sz:
            ev['sitzungen'] = sz
        d['termine'].append(ev)
    alle_org['plenum'] = {'name': 'Séance publique', 'art': 'plenum', 'seite': '', 'piraten': [], 'ics': False}

    try:
        od = rueckwirkend(J, out, idx_alt.get('od110', ''))
        if od:
            idx_od = od
        else:
            idx_od = idx_alt.get('od110', '')
    except Exception as e:
        print('Open Data 110 nicht verarbeitet:', repr(e)); idx_od = idx_alt.get('od110', '')

    wochen = collections.Counter()
    for y, d in sorted(J.items()):
        if not d['termine']:
            continue
        d['termine'].sort(key=lambda t: (t['start'], t['id']))
        for t in d['termine']:
            dt = datetime.date.fromisoformat(t['start'][:10]); iy, iw, _ = dt.isocalendar()
            wochen[f'{iy}-W{iw:02d}'] += 1
        (out / f'{y}.json').write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    idx = {'stand': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
           'jahre': sorted(y for y, d in J.items() if d['termine']), 'wochen': dict(sorted(wochen.items())),
           'organe': dict(sorted(alle_org.items(), key=lambda x: x[1].get('name', ''))), 'feeds': ok_feeds, 'od110': idx_od,
           'abst_bis': max(pt) if pt else ''}
    idx_p.write_text(json.dumps(idx, ensure_ascii=False, indent=0), encoding='utf-8')
    print(f'{ok_feeds} Kalender gelesen, {len(neu)} kommende Termine, {sum(wochen.values())} Termine im Archiv, '
          f'{sum(1 for o in org.values() if o["piraten"])} Organe mit Piraten')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else '.')
