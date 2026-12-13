#!/usr/bin/env python3
"""Parteifinanzen für parteicheck.lu. Läuft in GitHub Actions (parteifinanzen.yml), monatlich und manuell.

Quelle: chd.lu, Seite „Parteienfinanzierung“ (robots.txt erlaubt sie und /sites/default/files/).
Dort veröffentlicht die Chamber je Partei und Jahr „Comptes et bilans“ (ab Geschäftsjahr 2008, einheitliches
Schema seit 2013) und je Jahr den Bericht der Cour des comptes. Zusätzliche Dokumente (z. B. Sonderberichte der
Cour des comptes) stehen in src/data/parteifinanzen_quellen.json.

Viele Bilanzen sind Bildscans. Darum liest Claude (Anthropic-API, Batch = halber Preis) jedes PDF einmal und gibt
ein festes JSON-Schema zurück. Ergebnis je PDF-Adresse in src/site/data/parteifinanzen/extrakt.json; eine Adresse
wird nie neu gelesen. Ein noch laufender Batch steht in zustand.json und wird beim nächsten Lauf abgeholt.
Ohne ANTHROPIC_API_KEY wird nichts gelesen, nur seite.json aus dem Bestand neu gebaut.

  python pipeline/parteifinanzen_import.py                     # Index, neue PDFs per Batch, seite.json
  python pipeline/parteifinanzen_import.py --max 5 --warten 60 # Test: höchstens 5 neue PDFs, 60 min warten
  python pipeline/parteifinanzen_import.py --nur-seite         # nur seite.json aus dem Bestand
"""
import argparse, base64, datetime, hashlib, html, json, os, pathlib, re, sys, time, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'src/site/data/parteifinanzen'
QUELLEN = ROOT / 'src/data/parteifinanzen_quellen.json'
UA = {'User-Agent': 'parteicheck.lu (nicht-kommerziell, mit Quellenangabe)'}
SEITEN = ['https://www.chd.lu/de/parteienfinanzierung', 'https://www.chd.lu/fr/financement-des-partis-politiques']
MODELL = 'claude-opus-5-5'

# Dateiname -> Partei-ID (wie in stammdaten.json; neue Parteien bekommen eigene IDs)
PARTEIEN = [('piraten', r'pirat'), ('csv', r'(^|[^a-z])csv'), ('dp', r'(^|[^a-z])dp([^a-z]|$)'), ('lsap', r'lsap'),
            ('greng', r'gr(e|é|_c3_a9|%c3%a9)ng'), ('lenk', r'l(e|é|_c3_a9|%c3%a9)nk'), ('adr', r'(^|[^a-z])adr'),
            ('fokus', r'fokus'), ('kpl', r'(^|[^a-z])kpl'), ('pid', r'(^|[^a-z])pid')]
PARTEI_IDS = [p for p, _ in PARTEIEN]

N = {'type': ['number', 'null']}
Z = {'type': 'number'}                     # Bilanz-Schema: Unions sind begrenzt (max. 16) → fehlende Werte über „fehlend“
_gruppe = lambda felder: {'type': 'object', 'additionalProperties': False, 'required': list(felder),
                          'properties': {k: dict(Z, description=v) for k, v in felder.items()}}
EINNAHMEN = {
    'dotation': 'Financement public: dotation annuelle (montant forfaitaire + variable), ohne Wahlkampferstattung',
    'wahlkampf': 'Financement public: remboursement / participation aux frais de campagnes électorales',
    'beitraege': 'Cotisations des adhérents (Mitgliedsbeiträge)',
    'mandatstraeger': 'Contributions des mandataires du parti politique (Abgaben von Mandatsträgern)',
    'komponenten': 'Contributions versées par les composantes du parti (Sektionen, Jugend …)',
    'spenden': 'Dons, donations ou legs',
    'sonstige': 'Autres produits d\'exploitation und alles Übrige, das in keine andere Zeile passt (ohne Finanzerträge)',
    'finanz': 'Produits financiers',
    'gesamt': 'Summe aller Erträge laut Dokument (ohne Verlust des Jahres); wenn keine Summe angegeben: null'}
AUSGABEN = {
    'kommunikation': 'Communication / Propaganda / Wahlkampf- und Werbekosten',
    'personal': 'Frais de personnel',
    'hilfen': 'Aides financières (an Komponenten, Jugend, Dritte)',
    'extern': 'Autres charges externes + Consommation de marchandises (Miete, Büro, Honorare …)',
    'abschreibungen': 'Dotations aux corrections de valeur et aux provisions',
    'sonstige': 'Autres charges d\'exploitation, charges financières und alles Übrige',
    'gesamt': 'Summe aller Aufwendungen laut Dokument (ohne Gewinn des Jahres); wenn keine Summe angegeben: null'}
BILANZ = {
    'aktiva': 'Total de l\'actif (= Bilanzsumme)',
    'liquide': 'Avoirs en banques, CCP et caisse',
    'eigenkapital': 'Fonds propres insgesamt (inkl. Ergebnis des Jahres); negativ, wenn negativ',
    'schulden': 'Dettes insgesamt (alle Verbindlichkeiten, ohne Rückstellungen und Rechnungsabgrenzung)',
    'ergebnis': 'Résultat de l\'exercice: Gewinn positiv, Verlust negativ'}
SCHEMA_BILANZ = {
    'type': 'object', 'additionalProperties': False,
    'required': ['lesbar', 'partei', 'geschaeftsjahr', 'einnahmen', 'ausgaben', 'bilanz', 'vorjahr', 'fehlend', 'hinweis'],
    'properties': {
        'lesbar': {'type': 'boolean', 'description': 'false, wenn Zahlen nicht sicher lesbar sind'},
        'partei': {'type': 'string', 'description': 'Name der Partei wie im Dokument'},
        'geschaeftsjahr': {'type': 'integer', 'description': 'Geschäftsjahr, um das es geht (nicht das Vorjahr der Vergleichsspalte)'},
        'einnahmen': _gruppe(EINNAHMEN), 'ausgaben': _gruppe(AUSGABEN), 'bilanz': _gruppe(BILANZ),
        'vorjahr': _gruppe({'einnahmen_gesamt': 'Summe Erträge des Vorjahres, falls als Vergleichsspalte angegeben',
                            'ausgaben_gesamt': 'Summe Aufwendungen des Vorjahres, falls angegeben',
                            'aktiva': 'Bilanzsumme des Vorjahres, falls angegeben'}),
        'fehlend': {'type': 'array', 'items': {'type': 'string', 'enum': [f'{g}.{k}' for g, d in
                    (('einnahmen', EINNAHMEN), ('ausgaben', AUSGABEN), ('bilanz', BILANZ)) for k in d] +
                    ['vorjahr.einnahmen_gesamt', 'vorjahr.ausgaben_gesamt', 'vorjahr.aktiva']},
                    'description': 'alle Felder, die im Dokument nicht vorkommen oder unleserlich sind (dort 0 eintragen)'},
        'hinweis': {'type': 'string', 'description': 'kurz auf Deutsch: Besonderheiten (z. B. nur Einnahmen-Ausgaben-Rechnung, '
                                                     'Konten der Sektionen enthalten/nicht enthalten, unleserliche Stellen); sonst ""'}}}
ANWEISUNG_BILANZ = """Das Dokument enthält die Jahresrechnung („comptes et bilan“) einer luxemburgischen politischen Partei,
wie sie nach dem Parteienfinanzierungsgesetz von 2007 bei der Chamber hinterlegt und veröffentlicht wird.
Übertrage die Zahlen des Geschäftsjahres in Euro (Zahl ohne Tausenderpunkte, Dezimalpunkt) in das Schema.
- Nimm die Spalte des Geschäftsjahres, nicht die Vergleichsspalte des Vorjahres (die gehört nach „vorjahr“).
- Ordne jede Ertrags- und Aufwandszeile genau einem Feld zu, so dass die Felder zusammen die Summe ergeben. Fasse
  Unterpositionen zusammen. Was nicht passt, kommt in „sonstige“.
- Steht eine Position nicht im Dokument, trage 0 ein UND nimm das Feld in „fehlend“ auf (ein echter Betrag 0,00 gehört nicht nach „fehlend“). Erfinde nichts, rechne nichts aus, was nicht dasteht;
  nur Summen über Unterpositionen eines Feldes darfst du bilden.
- Alte Dokumente (vor 2013) haben oft ein anderes Schema oder nur eine Einnahmen-Ausgaben-Rechnung: ordne sinngemäß zu
  und vermerke es im Hinweis.
- Ist ein Betrag unleserlich, 0 + „fehlend“ und im Hinweis vermerken; ist das ganze Dokument nicht sicher lesbar, lesbar=false."""

FESTSTELLUNG = {'type': 'object', 'additionalProperties': False,
                'required': ['partei', 'partei_name', 'art', 'text_de', 'text_fr', 'text_lb', 'seite'],
                'properties': {
                    'partei': {'type': 'string', 'enum': PARTEI_IDS + ['andere', 'alle']},
                    'partei_name': {'type': 'string', 'description': 'Name wie im Bericht'},
                    'art': {'type': 'string', 'enum': ['verstoss', 'mangel', 'empfehlung', 'ok'],
                            'description': 'verstoss = Verstoß gegen das Gesetz festgestellt; mangel = formaler/buchhalterischer Mangel; '
                                           'empfehlung = Hinweis/Empfehlung; ok = ausdrücklich keine Beanstandung'},
                    'text_de': {'type': 'string', 'description': 'ein bis zwei sachliche Sätze, Deutsch, ohne Wertung über den Bericht hinaus'},
                    'text_fr': {'type': 'string', 'description': 'derselbe Inhalt auf Französisch'},
                    'text_lb': {'type': 'string', 'description': 'derselbe Inhalt auf Luxemburgisch'},
                    'seite': {'type': 'integer', 'description': 'PDF-Seite (1 = erste Seite der Datei), auf der das steht'}}}
SCHEMA_CC = {
    'type': 'object', 'additionalProperties': False,
    'required': ['geschaeftsjahr', 'art', 'dotation_tabelle', 'feststellungen', 'zusammenfassung_de', 'zusammenfassung_fr', 'zusammenfassung_lb'],
    'properties': {
        'geschaeftsjahr': {'type': 'integer', 'description': 'geprüftes Geschäftsjahr (bei Sonderberichten: letztes geprüftes Jahr)'},
        'art': {'type': 'string', 'enum': ['jahresbericht', 'sonderbericht', 'anderes']},
        'dotation_tabelle': {'type': 'array', 'description': 'Tabelle Dotation/Recettes globales je Partei, falls vorhanden; sonst leer',
                             'items': {'type': 'object', 'additionalProperties': False,
                                       'required': ['partei', 'partei_name', 'dotation', 'einnahmen_gesamt', 'anteil_prozent'],
                                       'properties': {'partei': {'type': 'string', 'enum': PARTEI_IDS + ['andere']},
                                                      'partei_name': {'type': 'string'},
                                                      'dotation': N, 'einnahmen_gesamt': N, 'anteil_prozent': N}}},
        'feststellungen': {'type': 'array', 'items': FESTSTELLUNG},
        'zusammenfassung_de': {'type': 'string', 'description': 'zwei bis drei sachliche Sätze zum Gesamtergebnis'},
        'zusammenfassung_fr': {'type': 'string'}, 'zusammenfassung_lb': {'type': 'string'}}}
ANWEISUNG_CC = """Das Dokument ist ein Bericht der luxemburgischen Cour des comptes über die Einhaltung des Parteienfinanzierungsgesetzes
(Jahresbericht über ein Geschäftsjahr oder Sonderbericht zu einer Partei).
- dotation_tabelle: die Tabelle zur Dotation und den Gesamteinnahmen je Partei, Zahlen in Euro (ohne Tausenderpunkte), Anteil in Prozent.
  Bei „Recettes globales“ und „Recettes globales ajustées“ nimm die nicht angepasste Spalte.
- feststellungen: jede Feststellung des Hofes zu einer bestimmten Partei als eigener Eintrag (bei mehreren Punkten zu einer Partei mehrere Einträge),
  allgemeine Punkte mit partei="alle". Nur, was der Hof selbst feststellt; Antworten der Parteien nicht als Feststellung, aber wenn eine Partei
  einen Punkt bereits behoben hat, darf das im Satz stehen. Gib die PDF-Seite an.
- Schreib neutral und knapp, für alle Parteien nach denselben Maßstäben. Keine Namen von Privatpersonen (Spender, Mitarbeiter).
- Parteien ohne eigene ID: partei="andere" und den Namen in partei_name."""


def get(url, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def lade(name, leer):
    f = OUT / name
    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else leer


def speichere(name, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')


def einordnen(url):
    """PDF-Adresse -> {'art': 'bilanz'|'cc', 'partei', 'jahr'} oder None."""
    name = urllib.parse.unquote(url.rsplit('/', 1)[-1]).lower()
    ordner = re.search(r'/files/(\d{4})-(\d\d)/', url)
    jahre = re.findall(r'(20[0-3]\d)', name)
    jahr = int(jahre[-1]) if jahre else (int(ordner.group(1)) - 2 if ordner else None)   # 2026-01/csv-bilan.pdf = 2024
    if name.startswith('cc') or 'rapport' in name:
        return {'art': 'cc', 'partei': None, 'jahr': jahr}
    if 'donateur' in name:
        return None                                    # Spenderliste: Namen von Privatpersonen, nicht übernehmen
    if 'bilan' in name or 'compte' in name:
        name2 = name.replace(' ', '_')
        for p, rx in PARTEIEN:
            if re.search(rx, name2):
                return {'art': 'bilanz', 'partei': p, 'jahr': jahr}
        return {'art': 'bilanz', 'partei': 'andere', 'jahr': jahr}
    return None


def index():
    """Alle PDF-Links der chd.lu-Seiten + zusätzliche Quellen."""
    docs = {}
    for s in SEITEN:
        try:
            t = get(s).decode('utf-8', 'replace')
        except Exception as e:
            print('Seite nicht erreichbar:', s, repr(e)[:120]); continue
        for h in re.findall(r'href="([^"]+\.pdf)"', t, flags=re.I):
            u = urllib.parse.urljoin('https://www.chd.lu/', html.unescape(h))
            u = u.replace('https://chd.lu/', 'https://www.chd.lu/')
            e = einordnen(u)
            if e:
                docs[u] = dict(e, url=u)
    extra = json.loads(QUELLEN.read_text(encoding='utf-8')) if QUELLEN.exists() else {'dokumente': []}
    for d in extra.get('dokumente', []):
        docs[d['url']] = {'art': d['art'], 'partei': d.get('partei'), 'jahr': d.get('jahr'), 'url': d['url'], 'titel': d.get('titel')}
    return docs


def cid(url):
    return 'pf-' + hashlib.sha1(url.encode()).hexdigest()[:20]


def anfrage(doc):
    data = base64.b64encode(get(doc['url'])).decode()
    schema, text = (SCHEMA_CC, ANWEISUNG_CC) if doc['art'] == 'cc' else (SCHEMA_BILANZ, ANWEISUNG_BILANZ)
    return {'model': MODELL, 'max_tokens': 32000,
            'output_config': {'effort': 'medium', 'format': {'type': 'json_schema', 'schema': schema}},
            'messages': [{'role': 'user', 'content': [
                {'type': 'document', 'source': {'type': 'base64', 'media_type': 'application/pdf', 'data': data}},
                {'type': 'text', 'text': text}]}]}


def batch_abholen(client, zustand, extrakt, docs):
    bid = zustand.get('batch')
    if not bid:
        return True
    b = client.messages.batches.retrieve(bid)
    if b.processing_status != 'ended':
        print('Batch', bid, 'läuft noch:', b.request_counts)
        return False
    urls = zustand.get('batch_urls', {})
    ok = fehler = 0
    for r in client.messages.batches.results(bid):
        url = urls.get(r.custom_id)
        if not url:
            continue
        if r.result.type == 'succeeded' and r.result.message.stop_reason == 'end_turn':
            m = r.result.message
            try:
                x = json.loads(next(c.text for c in m.content if c.type == 'text'))
            except Exception as e:
                print('Antwort nicht lesbar:', url[-50:], repr(e)[:80]); fehler += 1; continue
            for pfad in x.pop('fehlend', []):          # fehlende Werte als null speichern
                g, k = pfad.split('.')
                if isinstance(x.get(g), dict) and k in x[g]:
                    x[g][k] = None
            x['_modell'] = m.model
            x['_gelesen'] = datetime.date.today().isoformat()
            x['_tokens'] = [m.usage.input_tokens, m.usage.output_tokens]
            extrakt[url] = x; ok += 1
        else:
            fehler += 1
            info = r.result.error.error if r.result.type == 'errored' else getattr(getattr(r.result, 'message', None), 'stop_reason', '')
            print('nicht gelesen:', url[-60:], r.result.type, str(info)[:400])
    print(f'Batch {bid}: {ok} gelesen, {fehler} Fehler (werden beim nächsten Lauf neu versucht)')
    zustand.pop('batch', None); zustand.pop('batch_urls', None)
    return True


def lesen(docs, extrakt, zustand, maximal, warten_min):
    if not os.environ.get('ANTHROPIC_API_KEY'):
        print('kein ANTHROPIC_API_KEY – es wird nichts gelesen'); return
    import anthropic
    client = anthropic.Anthropic()
    if not batch_abholen(client, zustand, extrakt, docs):
        return
    offen = [d for u, d in sorted(docs.items(), key=lambda kv: (-(kv[1].get('jahr') or 0), kv[0])) if u not in extrakt]
    if maximal is not None:
        offen = offen[:maximal]
    if not offen:
        print('keine neuen PDFs'); return
    reqs, urls = [], {}
    for d in offen:
        try:
            reqs.append({'custom_id': cid(d['url']), 'params': anfrage(d)}); urls[cid(d['url'])] = d['url']
        except Exception as e:
            print('PDF nicht geladen:', d['url'][-60:], repr(e)[:100])
        time.sleep(1)                                       # chd.lu schonen
    b = client.messages.batches.create(requests=reqs)
    zustand['batch'], zustand['batch_urls'] = b.id, urls
    speichere('zustand.json', zustand)
    print('Batch', b.id, 'mit', len(reqs), 'PDFs gestartet')
    ende = time.time() + warten_min * 60
    while time.time() < ende:
        time.sleep(60)
        if batch_abholen(client, zustand, extrakt, docs):
            break


# ---------- Auswertung für die Seite

def nah(a, b, tol=0.02):
    return a is not None and b is not None and abs(a - b) <= max(5.0, tol * max(abs(a), abs(b)))


def summe(g, ohne='gesamt'):
    w = [v for k, v in g.items() if k != ohne and v is not None]
    return round(sum(w), 2) if w else None


def seite(docs, extrakt):
    jahre, berichte = {}, []
    cc_dot = {}                                             # (partei, jahr) -> Dotation laut Cour des comptes
    for u, d in docs.items():
        x = extrakt.get(u)
        if not x or d['art'] != 'cc' or x['art'] != 'jahresbericht':
            continue                                        # Regel: nur reguläre Jahresberichte, keine Sonderberichte
        j = x['geschaeftsjahr']
        for z in x['dotation_tabelle']:
            if z['partei'] != 'andere':
                cc_dot[(z['partei'], j)] = z
        berichte.append({'jahr': j, 'art': x['art'], 'url': u, 'titel': d.get('titel'),
                         'tabelle': x['dotation_tabelle'], 'feststellungen': x['feststellungen'],
                         'zusammenfassung': {l: x['zusammenfassung_' + l] for l in ('de', 'fr', 'lb')}})
    berichte.sort(key=lambda b: (-b['jahr'], b['art']))

    for u, d in sorted(docs.items(), key=lambda kv: kv[0]):   # spätere Ordner (z. B. 2026-01) überschreiben ältere
        x = extrakt.get(u)
        if not x or d['art'] != 'bilanz':
            continue
        p, j = d['partei'], x['geschaeftsjahr']
        pruef = []
        if d.get('jahr') and d['jahr'] != j:
            pruef.append(f'Jahr laut Dateiname {d["jahr"]}')
        if not x['lesbar']:
            pruef.append('nicht sicher lesbar')
        e, a, bz = x['einnahmen'], x['ausgaben'], x['bilanz']
        se, sa = summe(e), summe(a)
        eg, ag = e['gesamt'] if e['gesamt'] is not None else se, a['gesamt'] if a['gesamt'] is not None else sa
        if e['gesamt'] is not None and se is not None and not nah(se, e['gesamt']):
            pruef.append('Einnahmen-Positionen ≠ Summe')
        if a['gesamt'] is not None and sa is not None and not nah(sa, a['gesamt']):
            pruef.append('Ausgaben-Positionen ≠ Summe')
        if eg is not None and ag is not None and bz['ergebnis'] is not None and not nah(eg - ag, bz['ergebnis']):
            pruef.append('Ergebnis ≠ Einnahmen − Ausgaben')
        cc = cc_dot.get((p, j))
        if eg is None and cc and cc['einnahmen_gesamt'] is not None:   # Jahresrechnung ohne Ertragsseite veröffentlicht
            eg = cc['einnahmen_gesamt']
            if e['dotation'] is None:
                e = dict(e, dotation=cc['dotation'])
            pruef.append('Einnahmen fehlen im veröffentlichten PDF; Summe und Dotation aus dem Bericht der Cour des comptes')
        if cc and cc['dotation'] is not None and e['dotation'] is not None and not nah(cc['dotation'], e['dotation'] + (e['wahlkampf'] or 0)) \
                and not nah(cc['dotation'], e['dotation']):
            pruef.append('Dotation weicht vom Bericht der Cour des comptes ab')
        jahre.setdefault(p, {})[str(j)] = {
            'einnahmen': dict(e, gesamt=eg), 'ausgaben': dict(a, gesamt=ag), 'bilanz': bz,
            'quelle': u, 'hinweis': x.get('hinweis', ''), 'pruef': pruef,
            'cc': {'dotation': cc['dotation'], 'einnahmen_gesamt': cc['einnahmen_gesamt'], 'anteil': cc['anteil_prozent']} if cc else None}
    # Gegenprobe Vorjahresspalte: weicht sie stark vom Vorjahresdokument ab, beide markieren
    for p, js in jahre.items():
        for j, z in js.items():
            v = js.get(str(int(j) - 1))
            vj = extrakt[z['quelle']]['vorjahr']
            if v and vj['einnahmen_gesamt'] is not None and not nah(vj['einnahmen_gesamt'], v['einnahmen']['gesamt'], 0.05):
                v['pruef'].append(f'Folgejahr nennt andere Vorjahreseinnahmen ({vj["einnahmen_gesamt"]:,.0f} €)')
    q = json.loads(QUELLEN.read_text(encoding='utf-8')) if QUELLEN.exists() else {}
    return {'stand': datetime.date.today().isoformat(), 'quelle_seite': SEITEN[0],
            'wahlen': q.get('wahlen', {}), 'parteien_extra': q.get('parteien_extra', []),
            'parteien': jahre, 'berichte': berichte,
            'dokumente': len(docs), 'gelesen': sum(1 for u in docs if u in extrakt)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--max', type=int, default=None, help='höchstens so viele neue PDFs')
    ap.add_argument('--warten', type=int, default=50, help='Minuten auf den Batch warten')
    ap.add_argument('--nur-seite', action='store_true')
    a = ap.parse_args()
    extrakt, zustand = lade('extrakt.json', {}), lade('zustand.json', {})
    alt = lade('dokumente.json', {})
    docs = alt if a.nur_seite else (index() or alt)
    if not a.nur_seite:
        print(len(docs), 'Dokumente,', sum(1 for u in docs if u in extrakt), 'bereits gelesen')
        speichere('dokumente.json', docs)
        try:
            lesen(docs, extrakt, zustand, a.max, a.warten)
        finally:
            speichere('extrakt.json', extrakt); speichere('zustand.json', zustand)
    s = seite(docs, extrakt)
    speichere('seite.json', s)
    print('seite.json:', s['gelesen'], 'von', s['dokumente'], 'gelesen,', len(s['berichte']), 'Berichte,',
          sum(len(v) for v in s['parteien'].values()), 'Parteijahre,',
          sum(len(z['pruef']) > 0 for v in s['parteien'].values() for z in v.values()), 'mit Prüfhinweis')


if __name__ == '__main__':
    main()
