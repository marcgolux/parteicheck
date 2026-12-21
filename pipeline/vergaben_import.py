"""Öffentliche Aufträge in Luxemburg aus dem EU-Amtsblatt (TED), Rubrik Infrastruktur/Baufirmen.

Quelle: TED-Tagespakete https://ted.europa.eu/packages/daily/<JJJJ><NNNNN> (tar.gz, alle Bekanntmachungen einer
Ausgabe des Supplement S). Wir behalten nur Vergabebekanntmachungen (Contract award notices) von Auftraggebern in
Luxemburg und speichern daraus je Bekanntmachung eine kompakte Zeile (kein Volltext). EU-Institutionen mit Sitz in
Luxemburg (Parlament, Kommission, EIB, …) werden ausgelassen: es geht um luxemburgisches Staats- und Gemeindegeld.

Formate:  R2.0.7/R2.0.8 (2011–2016, CONTRACT_AWARD/AWARD_OF_CONTRACT),
          R2.0.9 (2016–2023, F03_2014/F06_2014/…: AWARD_CONTRACT/AWARDED_CONTRACT),
          eForms (ab Ende 2023, UBL ContractAwardNotice).
Reine Textbekanntmachungen (OTH_NOT) enthalten keine strukturierten Gewinner und werden übersprungen.

Aufruf:
  python3 pipeline/vergaben_import.py <ziel> holen [--jahre 2011-2026] [--roh DIR]  Pakete laden, LU-Vergaben als XML in DIR
  python3 pipeline/vergaben_import.py <ziel> lesen [--roh DIR]                     XML -> <ziel>/data/vergaben/cache/<jahr>.json
  python3 pipeline/vergaben_import.py <ziel> bauen                                 cache -> <ziel>/data/vergaben/vergaben.json
  python3 pipeline/vergaben_import.py <ziel> neu                                   holen+lesen+bauen ab dem letzten Stand
<ziel> ist der Checkout von main (gebaute Seite).
"""
import argparse, concurrent.futures as cf, datetime as dt, io, json, os, pathlib, re, sys, tarfile, time, unicodedata, urllib.request, urllib.error
from lxml import etree

SRCROOT = pathlib.Path(__file__).resolve().parent.parent
GRUPPEN = SRCROOT / 'src' / 'data' / 'vergaben_gruppen.json'
# Ausgabe in die gebaute Seite (Branch main), wie bei den anderen Rubriken: <ziel>/data/vergaben/…
CACHE = STAND = OUT = None


def ziel_setzen(ziel):
    global CACHE, STAND, OUT
    d = pathlib.Path(ziel) / 'data' / 'vergaben'
    CACHE, STAND, OUT = d / 'cache', d / 'stand.json', d / 'vergaben.json'
UA = 'parteicheck.lu (oeffentliche Auftraege, nichtkommerziell)'


# ---------------------------------------------------------------- holen
def http(url, versuche=4):
    for i in range(versuche):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 404, b''
            time.sleep(4 * (i + 1))
        except Exception:
            time.sleep(4 * (i + 1))
    return 0, b''


def ist_lu_vergabe(s):
    h = s[:40000]
    if b'<TED_EXPORT' in h:
        return b'ISO_COUNTRY VALUE="LU"' in h and b'TD_DOCUMENT_TYPE CODE="7"' in h
    if b'ContractAwardNotice' in s[:3000] and b'>LUX<' in s:
        # Land des Auftraggebers: Organisation, auf die ContractingParty verweist
        m = re.search(rb'<cac:ContractingParty>.*?<cbc:ID[^>]*>([^<]+)</cbc:ID>', s, re.S)
        if not m:
            return False
        i = s.find(b'>' + m.group(1) + b'</cbc:ID>', s.find(b'efac:Organizations'))
        return i > 0 and b'>LUX<' in s[i:i + 3000].split(b'</efac:Organization>')[0]
    return False


def paket(pid, roh):
    st, b = http(f'https://ted.europa.eu/packages/daily/{pid}')
    if st != 200:
        return pid, st, 0
    n = 0
    try:
        t = tarfile.open(fileobj=io.BytesIO(b), mode='r:gz')
        for m in t:
            if not m.isfile() or not m.name.endswith('.xml'):
                continue
            s = t.extractfile(m).read()
            if ist_lu_vergabe(s):
                d = roh / pid[:4]; d.mkdir(parents=True, exist_ok=True)
                (d / os.path.basename(m.name)).write_bytes(s); n += 1
    except Exception as e:
        return pid, 'fehler ' + str(e)[:80], 0
    return pid, 200, n


def holen(ids, roh, threads=8):
    roh.mkdir(parents=True, exist_ok=True)
    fertig = []
    with cf.ThreadPoolExecutor(threads) as ex:
        for pid, st, n in ex.map(lambda p: paket(p, roh), ids):
            if st == 200:
                fertig.append(pid)
                if n:
                    print(pid, n, 'LU-Vergaben', flush=True)
            elif st != 404:
                print(pid, st, file=sys.stderr, flush=True)
    return fertig


# ---------------------------------------------------------------- lesen
def lname(el):
    return etree.QName(el).localname if isinstance(el.tag, str) else ''


def kinder(el, *namen):
    return [c for c in el.iter() if lname(c) in namen]


def erst(el, *namen):
    for c in el.iter():
        if lname(c) in namen:
            return c
    return None


def attr(el, name):
    return (el.get(name) or '') if el is not None else ''


def txt(el):
    return re.sub(r'\s+', ' ', ''.join(el.itertext())).strip() if el is not None else ''


def zahl(s):
    s = (s or '').strip().replace('\u00a0', '').replace(' ', '')
    if not s:
        return None
    if re.fullmatch(r'\d{1,3}(\.\d{3})+(,\d+)?', s):
        s = s.replace('.', '').replace(',', '.')
    s = s.replace(',', '.')
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def wert(el):
    """Betrag in EUR aus einem Wert-Element (verschiedene Formate), sonst None."""
    if el is None:
        return None
    cur = el.get('CURRENCY') or el.get('currencyID')
    if cur and cur != 'EUR':
        return None
    if el.get('FMTVAL'):
        return zahl(el.get('FMTVAL'))
    return zahl(el.text)


def eu_institution(form):
    v = attr(erst(form, 'CA_TYPE', 'TYPE_OF_CONTRACTING_AUTHORITY'), 'VALUE')
    return v.upper() in ('EU_INSTITUTION', 'EUROPEAN_INSTITUTION')


def pruefen(vergaben, gesamt):
    """Offensichtliche Tippfehler (Losbetrag > 20x Gesamtwert der Bekanntmachung) nicht mitzählen, Rohwert behalten."""
    if gesamt:
        for v in vergaben:
            if v['w'] and v['w'] > 20 * gesamt and v['w'] > 1e6:
                v['roh'], v['w'] = v['w'], None
    return vergaben


def lese_ted_export(root, datei):
    # Kopf
    doc = root.get('DOC_ID') or ''
    datum = txt(erst(root, 'DATE_PUB'))
    datum = f'{datum[:4]}-{datum[4:6]}-{datum[6:8]}' if len(datum) == 8 else ''
    cpv = attr(erst(root, 'ORIGINAL_CPV'), 'CODE')
    aa_typ = attr(erst(root, 'AA_AUTHORITY_TYPE'), 'CODE')
    nat = attr(erst(root, 'NC_CONTRACT_NATURE'), 'CODE')
    form = None
    for el in root.iter():
        if isinstance(el.tag, str) and el.get('CATEGORY') == 'ORIGINAL':
            form = el; break
    if form is None or lname(form) == 'OTH_NOT':
        return None
    if aa_typ == '5' or eu_institution(form):
        return {'skip': 'eu', 'id': doc}
    kauf = erst(form, 'CONTRACTING_BODY', 'CONTACTING_AUTHORITY_INFORMATION', 'CONTRACTING_ENTITY')
    kname = txt(erst(kauf, 'OFFICIALNAME', 'ORGANISATION')) if kauf is not None else ''
    if not kname:
        kname = txt(erst(root, 'AA_NAME'))
    # Abteilungsnamen ohne Behörde ("Service de la canalisation") um den Ort ergänzen
    ort = txt(erst(kauf, 'TOWN')) if kauf is not None else ''
    if re.match(r'(service|direction|département|departement|division|cellule)\b', kname, re.I) and ort and ort.lower() not in kname.lower():
        kname = f'{kname} ({ort})'
    titel = txt(erst(form, 'TITLE', 'TITLE_CONTRACT'))
    ctype = erst(form, 'TYPE_CONTRACT')
    art = (attr(ctype, 'CTYPE') or attr(ctype, 'VALUE') or {'1': 'WORKS', '2': 'SUPPLIES', '4': 'SERVICES'}.get(nat, '')).lower()
    gesamt = None
    vt = [e for e in kinder(form, 'VAL_TOTAL') if lname(e.getparent()) == 'OBJECT_CONTRACT']
    if vt:
        gesamt = wert(vt[0])
    vergaben = []
    for aw in kinder(form, 'AWARD_CONTRACT', 'AWARD_OF_CONTRACT'):
        if erst(aw, 'NO_AWARDED_CONTRACT') is not None:
            continue
        namen = []
        for op in kinder(aw, 'CONTRACTOR', 'ECONOMIC_OPERATOR_NAME_ADDRESS'):
            for n in kinder(op, 'OFFICIALNAME', 'ORGANISATION'):
                t = txt(n)
                if t and t not in namen:
                    namen.append(t)
        if not namen:
            continue
        land = [(c.get('VALUE') or '') for op in kinder(aw, 'CONTRACTOR', 'ECONOMIC_OPERATOR_NAME_ADDRESS') for c in kinder(op, 'COUNTRY')]
        betrag = None
        for tag in ('VAL_TOTAL', 'VALUE_COST'):
            for e in kinder(aw, tag):
                if lname(e.getparent()) in ('VAL_ESTIMATED_TOTAL',) or 'ESTIMATED' in lname(e.getparent()):
                    continue
                betrag = wert(e)
                if betrag is not None:
                    break
            if betrag is not None:
                break
        if betrag is None:
            lo = erst(aw, 'LOW_VALUE', 'LOW')
            betrag = wert(lo) if lo is not None else None
        lot = txt(erst(aw, 'TITLE', 'CONTRACT_TITLE'))
        vergaben.append({'f': namen, 'l': land, 'w': betrag, 'lot': lot[:160]})
    if not vergaben:
        return None
    if len(vergaben) == 1 and vergaben[0]['w'] is None and gesamt:
        vergaben[0]['w'] = gesamt
    pruefen(vergaben, gesamt)
    return {'id': doc, 'd': datum, 'k': kname, 't': titel, 'cpv': cpv[:8], 'art': art, 'v': vergaben}


def lese_eforms(root, datei):
    def ref(el):
        return txt(el) if el is not None else ''
    orgs = {}
    for o in kinder(root, 'Organization'):
        comp = erst(o, 'Company')
        if comp is None:
            continue
        oid = txt(erst(comp, 'PartyIdentification'))
        orgs[oid] = {'n': txt(erst(comp, 'PartyName')), 'land': txt(erst(erst(comp, 'PostalAddress') if erst(comp, 'PostalAddress') is not None else comp, 'IdentificationCode')),
                     'rcs': txt(erst(erst(comp, 'PartyLegalEntity'), 'CompanyID')) if erst(comp, 'PartyLegalEntity') is not None else ''}
    cp = erst(root, 'ContractingParty')
    if cp is None:
        return None
    kid = txt(erst(erst(cp, 'Party'), 'PartyIdentification'))
    kauf = orgs.get(kid, {})
    if kauf.get('land') != 'LUX':
        return None
    typ = txt(erst(cp, 'PartyTypeCode'))
    if typ.startswith('eu-') or typ in ('int-org',):
        return {'skip': 'eu', 'id': ''}
    pub = erst(root, 'NoticePublicationID')
    doc = txt(pub)
    datum = txt(erst(root, 'PublicationDate'))[:10]
    pp = [c for c in root if lname(c) == 'ProcurementProject']
    pp = pp[0] if pp else erst(root, 'ProcurementProject')
    titel = txt(erst(pp, 'Name')) if pp is not None else ''
    cpv = txt(erst(erst(pp, 'MainCommodityClassification'), 'ItemClassificationCode')) if pp is not None and erst(pp, 'MainCommodityClassification') is not None else ''
    art = txt(erst(pp, 'ProcurementTypeCode')) if pp is not None else ''
    lots = {}
    for lot in [c for c in root if lname(c) == 'ProcurementProjectLot']:
        lid = txt(erst(lot, 'ID'))
        lp = erst(lot, 'ProcurementProject')
        lots[lid] = txt(erst(lp, 'Name')) if lp is not None else ''
    tpa = {}
    for tp in kinder(root, 'TenderingParty'):
        if lname(tp.getparent()) != 'NoticeResult':
            continue
        i = erst(tp, 'ID')
        if i is None or not txt(i).startswith('TPA'):
            continue
        tpa[txt(i)] = [txt(erst(t, 'ID')) for t in kinder(tp, 'Tenderer')]
    tender = {}
    for lt in kinder(root, 'LotTender'):
        if lname(lt.getparent()) != 'NoticeResult':
            continue
        i = [c for c in lt if lname(c) == 'ID']
        if not i:
            continue
        amt = erst(lt, 'PayableAmount')
        tref = erst(lt, 'TenderingParty'); lref = erst(lt, 'TenderLot')
        tender[txt(i[0])] = {'w': wert(amt) if amt is not None else None, 'tp': txt(erst(tref, 'ID')) if tref is not None else '', 'lot': txt(erst(lref, 'ID')) if lref is not None else ''}
    vergaben = []
    for lr in kinder(root, 'LotResult'):
        if lname(lr.getparent()) != 'NoticeResult' or txt(erst(lr, 'TenderResultCode')) != 'selec-w':
            continue
        fw = erst(lr, 'FrameworkAgreementValues')
        fwmax = wert(erst(fw, 'MaximumValueAmount')) if fw is not None and erst(fw, 'MaximumValueAmount') is not None else None
        for lt in [c for c in lr if lname(c) == 'LotTender']:
            t = tender.get(txt(erst(lt, 'ID')))
            if not t:
                continue
            ids = tpa.get(t['tp'], [])
            namen = [orgs[o]['n'] for o in ids if o in orgs and orgs[o]['n']]
            if not namen:
                continue
            vergaben.append({'f': namen, 'l': [orgs[o]['land'][:2] for o in ids if o in orgs], 'rcs': [orgs[o]['rcs'] for o in ids if o in orgs],
                             'w': t['w'] if t['w'] is not None else fwmax, 'lot': lots.get(t['lot'], '')[:160]})
    if not vergaben:
        return None
    nr = [c for c in kinder(root, 'NoticeResult') if lname(c.getparent()) != 'NoticeResult']
    ta = [c for c in nr[0] if lname(c) == 'TotalAmount'] if nr else []
    pruefen(vergaben, wert(ta[0]) if ta else None)
    return {'id': doc, 'd': datum, 'k': kauf.get('n', ''), 't': titel, 'cpv': cpv[:8], 'art': art, 'v': vergaben}


def lese(datei):
    try:
        root = etree.parse(str(datei), etree.XMLParser(recover=True, huge_tree=True)).getroot()
    except Exception:
        return None
    if root is None:
        return None
    if lname(root) == 'TED_EXPORT':
        return lese_ted_export(root, datei)
    if lname(root) == 'ContractAwardNotice':
        return lese_eforms(root, datei)
    return None


def lesen(roh):
    CACHE.mkdir(parents=True, exist_ok=True)
    jahre = {}
    for d in sorted(p for p in roh.iterdir() if p.is_dir()):
        for f in sorted(d.glob('*.xml')):
            r = lese(f)
            if not r or r.get('skip') or not r.get('d'):
                continue
            jahre.setdefault(r['d'][:4], {})[r['id']] = r
    for j, rs in jahre.items():
        f = CACHE / f'{j}.json'
        alt = json.loads(f.read_text()) if f.exists() else {}
        alt.update(rs)
        f.write_text(json.dumps(alt, ensure_ascii=False, sort_keys=True, separators=(',', ':')))
        print(j, len(alt), 'Bekanntmachungen')


# ---------------------------------------------------------------- bauen
REGIERUNGEN = [
    {"id": "juncker-asselborn-2", "name": "Juncker–Asselborn II", "von": "2009-07-23", "bis": "2013-12-04", "parteien": ["csv", "lsap"]},
    {"id": "bettel-schneider", "name": "Bettel–Schneider", "von": "2013-12-04", "bis": "2018-12-05", "parteien": ["dp", "lsap", "greng"]},
    {"id": "bettel-2", "name": "Bettel II", "von": "2018-12-05", "bis": "2023-11-17", "parteien": ["dp", "lsap", "greng"]},
    {"id": "frieden", "name": "Frieden", "von": "2023-11-17", "bis": None, "parteien": ["csv", "dp"]},
]
# Für Straßen-, Brücken- und Staatsbauten (Ponts et Chaussées, Bâtiments publics, Fonds des routes/du rail) zuständige Minister.
BAUMINISTER = [
    {"von": "2004-07-31", "bis": "2009-07-23", "name": "Claude Wiseler", "partei": "csv", "amt": "Travaux publics"},
    {"von": "2009-07-23", "bis": "2013-12-04", "name": "Claude Wiseler", "partei": "csv", "amt": "Développement durable et Infrastructures"},
    {"von": "2013-12-04", "bis": "2023-11-17", "name": "François Bausch", "partei": "greng", "amt": "Développement durable et Infrastructures / Mobilité et Travaux publics"},
    {"von": "2023-11-17", "bis": None, "name": "Yuriko Backes", "partei": "dp", "amt": "Mobilité et Travaux publics"},
]

FORMEN = ['s a r l', 's a rl', 'sa r l', 'sarl', 's a', 'sa', 'scs', 'sas', 'sprl', 'srl', 'bvba', 'nv', 'n v', 'bv', 'b v', 'gmbh et co kg',
          'gmbh', 'ag', 'kg', 'ltd', 'limited', 'plc', 'spa', 's p a', 'sca', 'scrl', 'se', 'llc', 'asbl', 'secs', 'snc', 'ug']
FORM_RX = re.compile(r'(?:^|\s)(' + '|'.join(sorted((re.escape(f) for f in FORMEN), key=len, reverse=True)) + r')(?=\s|$)')


def norm(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    s = s.replace('&', ' et ').replace('+', ' et ')
    s = re.sub(r'[^a-z0-9 ]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    s = FORM_RX.sub(' ', ' ' + s + ' ')
    return re.sub(r'\s+', ' ', s).strip()


AM = re.compile(r'^\s*(association\s+momentan[ée]e|ass\.?\s*mom\.?|a\.\s?m\.|arbeitsgemeinschaft|arge|groupement(\s+momentan[ée]|\s+d.entreprises)?|consortium|joint venture|kmc|am)(?=[\s:«„"\-/]|$)[\s:«„"\-]*', re.I)
# Firmennamen mit Bindestrich, die nicht zerlegt werden dürfen
BINDESTRICH = ('karp kneip', 'kieffer omnitec', 'weiler bau', 'weiland bau', 'zahnen technik', 'universal bau', 'eliquo stulz', 'stulz planaqua', 'soclair', 'k boringen')


def partner(name):
    """Bietergemeinschaft in Einzelfirmen zerlegen: 'Association momentanée A / B (mandataire A)' -> [A, B]."""
    am = bool(AM.search(name))
    if not am and not (name.count('/') >= 1 and len(name) > 25) and ' — ' not in name and ' – ' not in name:
        return [name]
    t = AM.sub('', name)
    t = re.sub(r'\((mandataire|chef de file|federführend)[^)]*\)', '', t, flags=re.I)
    t = re.sub(r'\b(mandataire|chef de file)\b.*$', '', t, flags=re.I)
    t = re.sub(r'^(CPS\s+[^-–]+[-–]\s*)', '', t)          # Projektkürzel vor dem Bindestrich
    teile = [x.strip(' ,;-–—»“"') for x in re.split(r'\s*/\s*|\s+[-–—]\s+|\s*;\s*', t)]
    if am:
        neu = []
        for x in teile:
            if '-' in x and not any(b in norm(x) for b in BINDESTRICH):
                neu += [y.strip() for y in x.split('-')]
            else:
                neu.append(x)
        teile = neu
    teile = [x for x in teile if len(x) > 1]
    return teile or [name]


LEGAL_TAIL = re.compile(r'[\s,]+(s\.?\s?à\.?\s?r\.?\s?l\.?|s\.?\s?a\.?\s?r\.?\s?l\.?|sàrl|sarl|s\.?\s?a\.?|sa|gmbh(\s*&\s*co\.?\s*kg)?|ag|nv|n\.v\.|bv|b\.v\.|sprl|srl|sas|scs|ltd|plc|spa|s\.p\.a\.|kg|se)\.?$', re.I)


def anzeige(n):
    t = n.strip()
    for _ in range(2):
        t = LEGAL_TAIL.sub('', t).strip()
    return t or n


KAEUFER_ARTEN = [
    ('gemeinde', r"\b(administration communale|commune d|commune de|gemeinde|ville d|ville de|stadt |syndicat|sidero|siden|sivec|sicona|sigi|sidec|sidor|syvicol|schoulsyndikat|siers|minett-kompost|sudgaz|sebes|sese|sidest|sinec|sispolo|sicec|sivbec|esch-sur-alzette|differdange|dudelange|pétange|petange|centre intercommunal|office social)"),
    ('staat', r"\b(minist|administration|etat du grand|état du grand|gouvernement|ponts et chauss|bâtiments publics|batiments publics|direction de la défense|armée|police|ctie|centre des technologies de l'information|service des|inspection|agence de l'emploi|adem|douanes|cgdis|corps grand-ducal|institut national|chambre des députés|cour des comptes|haut-commissariat|fonds des routes|fonds du rail|maee|mobiliteit|parquet|cour supérieure|lycée|lycee|école|ecole|restena|statec|département des travaux publics|direction de la politique|direction de la coopération|direction des relations|direction de l'immigration|centre de technologie de l|centre de gestion informatique|office luxembourgeois|agence pour le développement de l'emploi|bibliothèque nationale|archives nationales|musée national|institut luxembourgeois de régulation|commission de surveillance|centre commun de la sécurité sociale|service des sites et monuments|administration de la gestion de l'eau|administration de la nature)"),
    ('etablissement', r"\b(chl|seo|cns|cna|lih|liser|list|lns|cfl|chem|chdn)\b|\b(chemins de fer|luxtram|fonds du logement|fonds kirchberg|fonds d'urbanisation|fonds belval|agora|snhbm|société nationale des habitations|université|universite|centre hospitalier|chem|hôpitaux robert|hopitaux robert|chdn|rehazenter|banque centrale|post luxembourg|entreprise des postes|creos|encevo|enovos|société electrique de l'our|lux-airport|société de l'aéroport|luxairport|cargolux|luxinnovation|observatoire|caisse nationale|ccss|fondation|luxembourg institute|liser|centre national|centre de recherche|sportlycée|coque|mudam|philharmonie|neimënster|abbaye|winwin|fonds de rénovation|fonds de compensation|luxconnect|verkéiersverbond|luxembourg for tourism|chambre de commerce|chambre des métiers|agence esanté|laboratoire national|zitha|servior|hôpital|hopital|maison de soins|croix-rouge)"),
]


def kaeufer_art(n):
    t = n.lower()
    for art, rx in KAEUFER_ARTEN:
        if re.search(rx, t):
            return art
    return 'andere'


def bauen():
    gr = json.loads(GRUPPEN.read_text(encoding='utf-8')) if GRUPPEN.exists() else {'gruppen': {}}
    gmuster = [(g, re.compile(rx)) for g, rxs in gr.get('gruppen', {}).items() for rx in rxs]
    kaeufer, kidx, firmen, fidx, E = [], {}, [], {}, []

    def kid(n):
        k = norm(n)
        if k not in kidx:
            kidx[k] = len(kaeufer); kaeufer.append({'n': n, 'a': kaeufer_art(n)})
        return kidx[k]

    def fid(n, land, rcs):
        k = norm(n)
        g = next((g for g, rx in gmuster if rx.search(k)), None)
        key = 'g:' + g if g else k
        if key not in fidx:
            fidx[key] = len(firmen); firmen.append({'n': g or anzeige(n), 'l': land, 'v': []})
        f = firmen[fidx[key]]
        if n not in f['v'] and len(f['v']) < 8:
            f['v'].append(n)
        if rcs and 'r' not in f:
            f['r'] = rcs
        return fidx[key]

    for datei in sorted(CACHE.glob('*.json')):
        for r in json.loads(datei.read_text()).values():
            pub = re.sub(r'^0+', '', r['id'])
            vs = []
            for v in r['v']:
                fs = []
                for i, n0 in enumerate(v['f']):
                    land = (v.get('l') or [])[i] if i < len(v.get('l') or []) else ''
                    rcs = (v.get('rcs') or [])[i] if i < len(v.get('rcs') or []) else ''
                    teile = partner(n0)
                    fs += [fid(n, land, rcs if len(teile) == 1 else '') for n in teile]
                z = [sorted(set(fs)), v['w'], v.get('lot', '')[:120]]
                if v.get('roh'):
                    z.append({'roh': v['roh']})
                vs.append(z)
            # Rahmenverträge mit mehreren Gewinnern: derselbe Höchstwert steht bei jedem Gewinner -> einmal zählen, aufteilen
            gl = {}
            for z in vs:
                if z[1]:
                    gl.setdefault((z[1], z[2]), []).append(z)
            for zs in gl.values():
                if len(zs) > 1:
                    for z in zs:
                        z[1] = round(z[1] / len(zs), 2)
                        z.append({'rahmen': len(zs)})
            E.append([pub, r['d'], kid(r['k']), r['t'][:200], r['cpv'], {'works': 'w', 'supplies': 's', 'services': 'd'}.get(r['art'], ''), vs])
    E.sort(key=lambda e: e[1], reverse=True)
    for f in firmen:
        if len(f['v']) == 1 and anzeige(f['v'][0]) == f['n']:
            del f['v']
    out = {'stand': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M'), 'quelle': 'TED – Supplement zum Amtsblatt der EU (ted.europa.eu), Vergabebekanntmachungen luxemburgischer Auftraggeber',
           'regierungen': REGIERUNGEN, 'bauminister': BAUMINISTER, 'kaeufer': kaeufer, 'firmen': firmen,
           'felder': ['ted', 'datum', 'kaeufer', 'titel', 'cpv', 'art (w=Bau, s=Lieferung, d=Dienstleistung)', '[[firmen], betrag_eur, los]'], 'e': E}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(len(E), 'Bekanntmachungen,', len(firmen), 'Firmen,', len(kaeufer), 'Auftraggeber ->', OUT, f'{OUT.stat().st_size // 1024} KB')


# ---------------------------------------------------------------- main
def pakete(jahre):
    return [f'{y}{i:05d}' for y in jahre for i in range(1, 262)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ziel')
    ap.add_argument('was', choices=['holen', 'lesen', 'bauen', 'neu'])
    ap.add_argument('--jahre', default='2011-%d' % dt.date.today().year)
    ap.add_argument('--roh', default='/tmp/ted-roh')
    ap.add_argument('--threads', type=int, default=8)
    a = ap.parse_args()
    ziel_setzen(a.ziel)
    roh = pathlib.Path(a.roh)
    if a.was == 'holen':
        j0, j1 = (int(x) for x in a.jahre.split('-'))
        holen(pakete(range(j0, j1 + 1)), roh, a.threads)
    elif a.was == 'lesen':
        lesen(roh)
    elif a.was == 'bauen':
        bauen()
    else:   # neu: Pakete nach dem letzten geladenen, plus etwas Überlappung
        st = json.loads(STAND.read_text()) if STAND.exists() else {'letztes': '201100000'}
        letztes = st['letztes']
        jahr = int(letztes[:4]); nr = int(letztes[4:])
        ids = [f'{jahr}{i:05d}' for i in range(max(1, nr - 3), 262)]
        if dt.date.today().year > jahr:
            ids += pakete(range(jahr + 1, dt.date.today().year + 1))
        fertig = holen(ids, roh, a.threads)
        if fertig:
            st['letztes'] = max(fertig + [letztes])
            STAND.parent.mkdir(parents=True, exist_ok=True)
            STAND.write_text(json.dumps(st))
        if roh.exists():
            lesen(roh)
        bauen()


if __name__ == '__main__':
    main()
