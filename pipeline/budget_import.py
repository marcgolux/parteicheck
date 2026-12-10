#!/usr/bin/env python3
"""Staatsausgaben für parteicheck.lu. Läuft in GitHub Actions (budget.yml), jährlich und manuell.

Zwei Quellen:
1. Eurostat COFOG (gov_10a_exp): Ausgaben des Gesamtstaats Luxemburg nach Aufgabenbereich,
   jährlich ab 1995, ausgeführte Ausgaben (nicht Planzahlen). -> src/site/data/budget/cofog.json
2. data.public.lu, Datensätze "budget-JJJJ" des Finanzministeriums (Staatshaushalt nach
   Ministerium). Struktur der Dateien wechselt über die Jahre, deshalb schreibt der Lauf
   zuerst ein Inventar (src/budget/inventar.json: Dateien, Blätter, Kopfzeilen), aus dem der
   Parser für die Ministeriums-Summen gebaut wird. -> src/site/data/budget/ministerien.json

  python pipeline/budget_import.py                 # beides
  python pipeline/budget_import.py --nur cofog
"""
import argparse, datetime, io, json, pathlib, re, sys, urllib.request

UA = {"User-Agent": "parteicheck-budget-import/1.0"}
EUROSTAT = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/gov_10a_exp"
            "?format=JSON&lang=en&geo=LU&sector=S13&na_item=TE&unit={unit}&sinceTimePeriod=2004")
EUROSTAT_WEB = "https://ec.europa.eu/eurostat/databrowser/view/gov_10a_exp/default/table"
DPL_SUCHE = "https://data.public.lu/api/1/datasets/?q=budget&page_size=100&page={seite}"

# COFOG-Abteilungen -> Themen der Seite
COFOG = {
    "GF01": ("Allgemeine öffentliche Verwaltung", "steuern"),
    "GF02": ("Verteidigung", "aussen"),
    "GF03": ("Öffentliche Ordnung und Sicherheit", "demokratie"),
    "GF04": ("Wirtschaftliche Angelegenheiten (inkl. Verkehr)", "mobilitaet"),
    "GF0405": ("davon Verkehr", "mobilitaet"),
    "GF05": ("Umweltschutz", "klima"),
    "GF06": ("Wohnungswesen und kommunale Einrichtungen", "wohnen"),
    "GF0601": ("davon Wohnungsbau", "wohnen"),
    "GF07": ("Gesundheit", "gesundheit"),
    "GF08": ("Freizeit, Sport, Kultur und Religion", "bildung"),
    "GF09": ("Bildung", "bildung"),
    "GF10": ("Soziale Sicherung", "renten"),
    "GF1002": ("davon Alter (Renten)", "renten"),
    "GF1004": ("davon Familie und Kinder", "kaufkraft"),
    "GF1005": ("davon Arbeitslosigkeit", "arbeit"),
}


def get(url, timeout=120):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def jsonstat_reihen(j):
    """Eurostat JSON-stat -> {cofog_code: {jahr: wert}}"""
    dims, size = j["id"], j["size"]
    idx = {d: j["dimension"][d]["category"]["index"] for d in dims}
    inv = {d: {v: k for k, v in idx[d].items()} for d in dims}
    out = {}
    for pos, wert in j["value"].items():
        pos, koord = int(pos), {}
        for d, s in zip(reversed(dims), reversed(size)):
            koord[d] = inv[d][pos % s]
            pos //= s
        out.setdefault(koord["cofog99"], {})[int(koord["time"])] = wert
    return out


def cofog(ziel):
    reihen = []
    daten = {}
    for unit in ("MIO_EUR", "PC_TOT"):
        daten[unit] = jsonstat_reihen(json.loads(get(EUROSTAT.format(unit=unit) + "".join(f"&cofog99={c}" for c in COFOG))))
    for code, (titel, thema) in COFOG.items():
        if code not in daten["MIO_EUR"]:
            continue
        reihen.append({
            "id": "cofog_" + code.lower(), "cofog": code, "thema": thema, "titel": titel,
            "mio_eur": sorted([j, round(v, 1)] for j, v in daten["MIO_EUR"][code].items()),
            "anteil_pct": sorted([j, round(v, 1)] for j, v in daten["PC_TOT"].get(code, {}).items()),
        })
    out = {"stand": datetime.date.today().isoformat(),
           "quelle": "Eurostat, gov_10a_exp (COFOG), Gesamtstaat S.13, Gesamtausgaben",
           "url": EUROSTAT_WEB, "lizenz": "Eurostat: Wiederverwendung mit Quellenangabe (CC BY 4.0)",
           "hinweis": "Ausgeführte Ausgaben des Gesamtstaats (Zentralstaat, Gemeinden, Sozialversicherung) nach Aufgabe, nicht nach Ministerium.",
           "reihen": reihen}
    (ziel / "cofog.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(len(reihen), "COFOG-Reihen")


SCHULDEN = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/gov_10dd_edpt1"
            "?format=JSON&lang=en&geo=LU&sector=S13&na_item=GD&unit={unit}&sinceTimePeriod=2004")


def schulden(ziel):
    """Maastricht-Schuldenstand des Gesamtstaats (Eurostat gov_10dd_edpt1), Mio. € und % BIP."""
    out = {"stand": datetime.date.today().isoformat(),
           "quelle": "Eurostat, gov_10dd_edpt1 (Bruttoschuldenstand nach Maastricht, Gesamtstaat S.13)",
           "url": "https://ec.europa.eu/eurostat/databrowser/view/gov_10dd_edpt1/default/table",
           "lizenz": "Eurostat: Wiederverwendung mit Quellenangabe (CC BY 4.0)"}
    for unit, key in (("MIO_EUR", "mio_eur"), ("PC_GDP", "pct_bip")):
        j = json.loads(get(SCHULDEN.format(unit=unit)))
        zeit = {v: k for k, v in j["dimension"]["time"]["category"]["index"].items()}
        n = j["size"][-1]
        out[key] = sorted([int(zeit[int(pos) % n]), round(v, 1)] for pos, v in j["value"].items())
    (ziel / "schulden.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("Schulden:", out["mio_eur"][-1], out["pct_bip"][-1])


def tabellen_vorschau(name, inhalt):
    """Blätter und erste Zeilen einer xls/xlsx/csv-Datei (für das Inventar)."""
    blaetter = []
    n = name.lower()
    if n.endswith(".csv"):
        text = inhalt.decode("utf-8", "replace").splitlines()
        return [{"blatt": "csv", "zeilen": len(text), "kopf": text[:12]}]
    if n.endswith(".xlsx"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(inhalt), read_only=True, data_only=True)
        for ws in wb.worksheets:
            rows = []
            for i, r in enumerate(ws.iter_rows(values_only=True)):
                if i >= 12:
                    break
                rows.append([str(c)[:60] if c is not None else "" for c in r[:14]])
            blaetter.append({"blatt": ws.title, "zeilen": ws.max_row, "kopf": rows})
    elif n.endswith(".xls"):
        import xlrd
        wb = xlrd.open_workbook(file_contents=inhalt)
        for sh in wb.sheets():
            rows = [[str(c)[:60] for c in sh.row_values(i)[:14]] for i in range(min(12, sh.nrows))]
            blaetter.append({"blatt": sh.name, "zeilen": sh.nrows, "kopf": rows})
    return blaetter


def budget_inventar(ablage):
    datensaetze, seite = [], 1
    while True:
        j = json.loads(get(DPL_SUCHE.format(seite=seite)))
        for d in j["data"]:
            if re.fullmatch(r"budget-\d{4}", d["slug"]) or re.search(r"budget|compte-general", d["slug"]):
                datensaetze.append(d)
        if not j.get("next_page") or seite > 5:
            break
        seite += 1
    inventar = []
    for d in sorted(datensaetze, key=lambda d: d["slug"]):
        eintrag = {"slug": d["slug"], "titel": d["title"], "organisation": (d.get("organization") or {}).get("name"),
                   "lizenz": d.get("license"), "seite": d.get("page"), "dateien": []}
        for r in d["resources"]:
            f = {"titel": r.get("title"), "format": r.get("format"), "url": r["url"], "groesse": r.get("filesize")}
            if (r.get("format") or "").lower() in ("xls", "xlsx", "csv") and (r.get("filesize") or 0) < 30_000_000:
                try:
                    f["blaetter"] = tabellen_vorschau(r["url"].split("?")[0], get(r["url"]))
                except Exception as e:
                    f["fehler"] = str(e)[:200]
            eintrag["dateien"].append(f)
        inventar.append(eintrag)
    (ablage / "inventar.json").write_text(json.dumps(inventar, ensure_ascii=False, indent=1))
    print(len(inventar), "Budget-Datensätze inventarisiert")


RESSORT_REGELN = [  # Reihenfolge zählt: erste passende Regel gewinnt
    ("wohnen", r"logement"), ("mobilit|transports|travaux publics|infrastructures", None),
    ("umwelt", r"environnement|climat"), ("bildung", r"[ée]ducation"), ("gesundheit", r"sant[ée]"),
    ("sozial", r"s[ée]curit[ée] sociale"), ("familie", r"famille"), ("arbeit", r"travail"),
    ("wirtschaft", r"[ée]conomie"), ("justiz", r"justice"), ("inneres", r"int[ée]rieur"),
    ("aeusseres", r"affaires [ée]trang[èe]res"), ("verteidigung", r"d[ée]fense"), ("finanzen", r"finances"),
]


def ressort_von(name):
    n = name.lower()
    for key, rx in RESSORT_REGELN:
        if rx is None:
            if re.search(key, n):
                return "mobilitaet"
        elif re.search(rx, n):
            return key
    return "andere"


def zahl(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def ausgaben_blatt(zeilen, budgetjahr):
    """zeilen: Liste von Listen (erste = Kopf). Liefert {"ist": {jahr: {nr: (name, eur)}}, "budget": {...}}"""
    kopf = [str(c or "").strip() for c in zeilen[0]]
    if "Type" not in kopf or "Libellé" not in kopf:
        return None
    i_typ, i_nr, i_lib = kopf.index("Type"), kopf.index("Numéro"), kopf.index("Libellé")
    spalten = {}
    for i, h in enumerate(kopf):
        m = re.fullmatch(r"Compte provisoire (\d{4})", h)
        if m:
            spalten[i] = ("ist", int(m.group(1)))
        m = re.fullmatch(r"(?:Budget vot[ée] )?(\d{4})", h)
        if m and int(m.group(1)) == budgetjahr:
            spalten[i] = ("budget", budgetjahr)
    out = {"ist": {}, "budget": {}}
    ist_ausgaben = False
    for z in zeilen[1:]:
        typ = str(z[i_typ] or "").strip()
        if typ == "Chapitre":
            ist_ausgaben = "DEPENSES" in str(z[i_lib] or "").upper()
        if typ != "Département" or not ist_ausgaben:
            continue
        nr, name = str(z[i_nr]).strip(), str(z[i_lib]).strip()
        for i, (art, jahr) in spalten.items():
            w = zahl(z[i]) if i < len(z) else None
            if w is None:
                continue
            d = out[art].setdefault(jahr, {})
            alt = d.get(nr, (name, 0.0))
            d[nr] = (name, alt[1] + w)
    return out if (out["ist"] or out["budget"]) else None


def budget_ministerien(ablage, ziel):
    import openpyxl
    inventar = json.loads((ablage / "inventar.json").read_text())
    ist, budget, quellen = {}, {}, []
    for e in inventar:
        m = re.fullmatch(r"budget-(\d{4})", e["slug"])
        if not m:
            continue
        bj = int(m.group(1))
        for f in e["dateien"]:
            if (f.get("format") or "").lower() != "xlsx" or not f.get("blaetter"):
                continue
            if not any(b["kopf"] and len(b["kopf"]) > 1 and "DEPENSES" in " ".join(map(str, b["kopf"][1])).upper() for b in f["blaetter"]):
                continue
            wb = openpyxl.load_workbook(io.BytesIO(get(f["url"])), read_only=True, data_only=True)
            for ws in wb.worksheets:
                zeilen = [list(r) for r in ws.iter_rows(values_only=True)]
                if not zeilen:
                    continue
                r = ausgaben_blatt(zeilen, bj)
                if not r:
                    continue
                for j, d in r["ist"].items():
                    if j not in ist or bj > ist[j][0]:   # neuester Bericht gewinnt
                        ist[j] = (bj, d)
                for j, d in r["budget"].items():
                    budget[j] = (bj, d)
                quellen.append({"budgetjahr": bj, "url": f["url"], "seite": e.get("seite")})
    def liste(d):
        return sorted(({"nr": nr, "name": n, "ressort": ressort_von(n), "eur": round(w)} for nr, (n, w) in d.items()), key=lambda x: x["nr"])
    out = {
        "stand": datetime.date.today().isoformat(),
        "quelle": "Ministère des Finances, Staatshaushalt (data.public.lu, Datensätze budget-JJJJ)",
        "lizenz": "CC0 (data.public.lu)",
        "hinweis": "Ist = Compte provisoire aus dem Haushaltsentwurf zwei Jahre später; Budget = verabschiedete Planzahlen. "
                   "Nur Zentralstaat, laufende und Kapitalausgaben je Ministerium (Département). Zuschnitte der Ministerien ändern sich.",
        "ist": {str(j): {"aus_budget": bj, "ministerien": liste(d)} for j, (bj, d) in sorted(ist.items())},
        "budget": {str(j): {"aus_budget": bj, "ministerien": liste(d)} for j, (bj, d) in sorted(budget.items())},
        "quellen": quellen,
    }
    (ziel / "ministerien.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("Ministerien: Ist-Jahre", sorted(ist), "Budgetjahre", sorted(budget))


def ressorts_einbetten(ablage, ziel):
    """Minister/Partei je Ressort und Regierung für die Seite bereitstellen."""
    r = ablage / "ressorts.json"
    if r.exists():
        (ziel / "ressorts.json").write_text(r.read_text())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ziel", default="src/site/data/budget")
    ap.add_argument("--ablage", default="src/budget")
    ap.add_argument("--nur", choices=["cofog", "budget"])
    a = ap.parse_args()
    ziel, ablage = pathlib.Path(a.ziel), pathlib.Path(a.ablage)
    ziel.mkdir(parents=True, exist_ok=True)
    ablage.mkdir(parents=True, exist_ok=True)
    fehler = 0
    schritte = (("cofog", lambda: cofog(ziel)), ("cofog", lambda: schulden(ziel)), ("budget", lambda: budget_inventar(ablage)),
                ("budget", lambda: budget_ministerien(ablage, ziel)), ("budget", lambda: ressorts_einbetten(ablage, ziel)))
    for name, fn in schritte:
        if a.nur and a.nur != name:
            continue
        try:
            fn()
        except Exception as e:
            fehler += 1
            print("FEHLER", name, repr(e), file=sys.stderr)
    sys.exit(1 if fehler >= 4 else 0)


if __name__ == "__main__":
    main()
