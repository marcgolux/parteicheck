"""Liest die Erklärungen finanzieller Interessen (DIF) und Kostenübernahmen (DPC) der Abgeordneten aus.

Die Erklärungen sind PDFs auf wdocs-pub.chd.lu, teils digital ausgefüllt, teils handschriftlich gescannt.
Darum liest Claude (Anthropic-API) jede PDF einmal und gibt ein festes JSON-Schema zurück. Ergebnis wird
je PDF-Adresse in <out>/finanzen.json gespeichert und nie neu gelesen, solange sich die Adresse nicht ändert
(eine neue Erklärung hat eine neue Adresse). Ohne ANTHROPIC_API_KEY oder ohne Paket „anthropic“ wird nichts
neu gelesen; der gespeicherte Stand bleibt.

Wird von abgeordnete_import.py aufgerufen: auszug(out, erklaerungen) -> {url: ergebnis}
"""
import base64, datetime, json, os, pathlib, time, urllib.request

MODELL = 'claude-opus-5-5'
MAX_NEU = 60                   # höchstens so viele neue PDFs je Lauf
MAX_SEK = 900                  # und höchstens so lange (Rest beim nächsten Lauf)
STUFEN = ['0', 'I', 'II', 'III', 'IV', 'V', 'VI', '']

_eintrag = {'type': 'object', 'additionalProperties': False, 'required': ['name', 'kategorie'],
            'properties': {'name': {'type': 'string', 'description': 'Tätigkeit, Mandat oder Organisation, wie in der Erklärung (ohne Nummerierung)'},
                           'kategorie': {'type': 'string', 'enum': STUFEN, 'description': 'angekreuzte Einkommensstufe; "" wenn keine erkennbar'}}}
_beteiligung = {'type': 'object', 'additionalProperties': False, 'required': ['name', 'anteil', 'kategorie'],
                'properties': {'name': {'type': 'string'}, 'anteil': {'type': 'string', 'description': 'Anteil/Halter wie angegeben, z. B. "50 %" oder "über X 100 %"; sonst ""'},
                               'kategorie': {'type': 'string', 'enum': STUFEN}}}
_liste = lambda x: {'type': 'array', 'items': x}
SCHEMA_DIF = {'type': 'object', 'additionalProperties': False,
              'required': ['lesbar', 'datum', 'vor_mandat', 'politische_mandate', 'taetigkeiten', 'politischer_urlaub', 'weitere_bezuege',
                           'gremien', 'gelegentlich', 'beteiligungen_politik', 'beteiligungen_einfluss', 'unterstuetzung', 'zusatz'],
              'properties': {
                  'lesbar': {'type': 'boolean', 'description': 'false, wenn die Erklärung (z. B. Handschrift) nicht sicher lesbar ist'},
                  'datum': {'type': 'string', 'description': 'Datum der Erklärung als JJJJ-MM-TT, sonst ""'},
                  'vor_mandat': _liste(_eintrag),
                  'politische_mandate': _liste(_eintrag),
                  'taetigkeiten': _liste(_eintrag),
                  'politischer_urlaub': _liste({'type': 'string'}),
                  'weitere_bezuege': _liste({'type': 'string'}),
                  'gremien': _liste(_eintrag),
                  'gelegentlich': _liste(_eintrag),
                  'beteiligungen_politik': _liste(_beteiligung),
                  'beteiligungen_einfluss': _liste(_beteiligung),
                  'unterstuetzung': {'type': 'object', 'additionalProperties': False, 'required': ['finanziell', 'personal', 'material'],
                                     'properties': {k: _liste({'type': 'string'}) for k in ('finanziell', 'personal', 'material')}},
                  'zusatz': {'type': 'string', 'description': 'Abschnitt I (zusätzliche Angaben), gekürzt auf das Wesentliche, sonst ""'}}}
SCHEMA_DPC = {'type': 'object', 'additionalProperties': False, 'required': ['lesbar', 'datum', 'anlass', 'ort', 'zeitraum', 'traeger', 'leistungen'],
              'properties': {'lesbar': {'type': 'boolean'}, 'datum': {'type': 'string', 'description': 'Datum des Schreibens JJJJ-MM-TT, sonst ""'},
                             'anlass': {'type': 'string', 'description': 'kurz, sachlich, Französisch wie im Dokument'},
                             'ort': {'type': 'string'}, 'zeitraum': {'type': 'string'},
                             'traeger': {'type': 'string', 'description': 'wer die Kosten übernimmt'},
                             'leistungen': _liste({'type': 'string'})}}

ANWEISUNG_DIF = """Das Dokument ist eine „Déclaration des intérêts financiers“ eines luxemburgischen Abgeordneten (Code de conduite, Art. 4).
Übertrage den Inhalt vollständig und wörtlich (Sprache des Dokuments, Schreibweise der Namen beibehalten) in das Schema:
- vor_mandat = Chapitre I; politische_mandate = II.A; taetigkeiten = II.B; politischer_urlaub = II.C (nur angekreuzte/genannte Punkte, kurz);
  weitere_bezuege = II.D; gremien = II.E; gelegentlich = II.F; beteiligungen_politik = II.G erste Tabelle (répercussions sur la politique publique);
  beteiligungen_einfluss = II.G zweite Tabelle (influence significative); unterstuetzung = II.H; zusatz = II.I.
- „néant“, „non applicable“, leere Zeilen -> leere Liste. Erfinde nichts. Kategorie nur, wenn ein Kreuz/Haken klar in einer Spalte 0, I … VI steht.
- Ist eine Stelle unleserlich, lass sie weg; ist das ganze Dokument nicht sicher lesbar, setze lesbar=false."""
ANWEISUNG_DPC = """Das Dokument ist eine Erklärung eines luxemburgischen Abgeordneten über Kosten (Reise, Unterkunft …), die Dritte übernommen haben.
Fülle das Schema sachlich und knapp aus, nur mit Angaben aus dem Dokument. Erfinde nichts."""


def _pdf(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'parteicheck-import'}), timeout=60) as r:
        return r.read()


def _lesen(client, url, art):
    data = base64.b64encode(_pdf(url)).decode()
    schema, text = (SCHEMA_DPC, ANWEISUNG_DPC) if art == 'prise_en_charge' else (SCHEMA_DIF, ANWEISUNG_DIF)
    r = client.beta.messages.create(
        model=MODELL, max_tokens=16000,
        betas=['server-side-fallback-2026-07-01'], fallbacks='default',
        output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': schema}},
        messages=[{'role': 'user', 'content': [
            {'type': 'document', 'source': {'type': 'base64', 'media_type': 'application/pdf', 'data': data}},
            {'type': 'text', 'text': text}]}])
    if r.stop_reason != 'end_turn':
        raise RuntimeError(f'stop_reason {r.stop_reason}')
    out = json.loads(next(b.text for b in r.content if b.type == 'text'))
    out['_modell'] = r.model
    return out


def auszug(out, erklaerungen):
    """erklaerungen: Liste von {'url', 'art'}; liefert {url: auszug} für alle bekannten (alt + neu gelesen)."""
    f = pathlib.Path(out) / 'finanzen.json'
    cache = json.load(open(f, encoding='utf-8')) if f.exists() else {}
    offen = [e for e in erklaerungen if e['url'] not in cache]
    if offen and not os.environ.get('ANTHROPIC_API_KEY'):
        print(f'Finanzerklärungen: {len(offen)} neue PDFs, aber kein ANTHROPIC_API_KEY – übersprungen')
        offen = []
    if offen:
        try:
            import anthropic
            client = anthropic.Anthropic()
        except Exception as e:
            print('Finanzerklärungen: Paket anthropic fehlt –', repr(e)[:100]); offen = []
    neu, t0 = 0, time.time()
    for e in offen[:MAX_NEU]:
        if time.time() - t0 > MAX_SEK:
            print('Finanzerklärungen: Zeitlimit, Rest beim nächsten Lauf'); break
        try:
            x = _lesen(client, e['url'], e['art'])
            x['_gelesen'] = datetime.date.today().isoformat()
            cache[e['url']] = x; neu += 1
            json.dump(cache, open(f, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
        except Exception as ex:
            print('Finanzerklärung', e['url'][-40:], 'nicht gelesen:', repr(ex)[:160])
        time.sleep(1)
    print(f'Finanzerklärungen: {neu} neu gelesen, {len(cache)} im Bestand')
    return cache
