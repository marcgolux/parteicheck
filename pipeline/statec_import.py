#!/usr/bin/env python3
"""STATEC/LUSTAT- und Observatoire-de-l'Habitat-Zeitreihen für parteicheck.lu.

Holt Jahreswerte ab 2004, verbindet sie mit den Regierungsperioden und schreibt
<ziel>/reihen.json. Läuft monatlich per GitHub Actions (Netzzugang zu
lustat.statec.lu und data.public.lu nötig).

  python pipeline/statec_import.py            # Standardpfade, Abruf online
  python pipeline/statec_import.py --offline  # nur aus src/statec/rohdaten.json neu ableiten

Fehlt eine Quelle beim Lauf, bleiben die bisherigen Werte dieser Reihe stehen.
"""
import argparse, datetime, io, json, pathlib, sys, urllib.request

START = 2004
LUSTAT = "https://lustat.statec.lu/rest/data/LU1,{flow},1.0/all?startPeriod=2004&dimensionAtObservation=AllDimensions&format=jsondata"
LUSTAT_WEB = "https://lustat.statec.lu/vis?df[id]={df}&df[ag]=LU1"
OH_API = "https://data.public.lu/api/1/datasets/prix-annonces-des-logements/"
OH_WEB = "https://data.public.lu/fr/datasets/prix-annonces-des-logements/"
UA = {"User-Agent": "parteicheck-statec-import/1.0"}

# Regierungen mit genauen Vereidigungsdaten (Annahme: aus allgemeinem Wissen,
# gegen gouvernement.lu prüfen). Parteien-IDs wie in stammdaten.json.
REGIERUNGEN = [
    {"id": "juncker-polfer", "name": "Juncker–Polfer", "von": "1999-08-07", "bis": "2004-07-31", "parteien": ["csv", "dp"], "premier": "Jean-Claude Juncker"},
    {"id": "juncker-asselborn-1", "name": "Juncker–Asselborn I", "von": "2004-07-31", "bis": "2009-07-23", "parteien": ["csv", "lsap"], "premier": "Jean-Claude Juncker"},
    {"id": "juncker-asselborn-2", "name": "Juncker–Asselborn II", "von": "2009-07-23", "bis": "2013-12-04", "parteien": ["csv", "lsap"], "premier": "Jean-Claude Juncker"},
    {"id": "bettel-schneider", "name": "Bettel–Schneider", "von": "2013-12-04", "bis": "2018-12-05", "parteien": ["dp", "lsap", "greng"], "premier": "Xavier Bettel"},
    {"id": "bettel-2", "name": "Bettel II", "von": "2018-12-05", "bis": "2023-11-17", "parteien": ["dp", "lsap", "greng"], "premier": "Xavier Bettel"},
    {"id": "frieden", "name": "Frieden", "von": "2023-11-17", "bis": None, "parteien": ["csv", "dp"], "premier": "Luc Frieden"},
]

# Rohreihen aus LUSTAT: key -> (Dataflow, Filter auf Dimensions-IDs)
LUSTAT_ROH = {
    "pop_total": ("DF_B1100", {"SPECIFICATION": "C01"}),
    "pop_lux_m": ("DF_B1100", {"SPECIFICATION": "C04"}),
    "pop_lux_f": ("DF_B1100", {"SPECIFICATION": "C07"}),
    "unemp_rate": ("DF_B3100", {"SPECIFICATION": "SL16"}),
    "domestic_emp": ("DF_B3100", {"SPECIFICATION": "SL01"}),
    "crossborder": ("DF_B3100", {"SPECIFICATION": "SL05"}),
    "ncpi": ("DSD_PRIX_CONSO@DF_E5100", {"FREQ": "A"}),
    "indexation_var": ("DSD_PRIX_EMS@DF_E5200", {"UNIT_MEASURE": "VARY"}),
    "permits_resid": ("DF_D4111", {"FREQ": "A", "PRODUCT_BCS": "CPA_F41001"}),
    "finished_dw": ("DF_D4200", {"BUILDINGS": "B02", "SPECIFICATION": "L01"}),
    "ssm_unskilled": ("DF_C1201", {"SPECIFICATION": "S03"}),
    "ghg_co2_energy": ("DF_A3206", {"GAS": "G01", "SPECIFICATION": "SL01"}),
    "rail_pass": ("DF_D6203", {"SPECIFICATION": "SL01"}),
    "road_dead": ("DSD_ACCIDENT@DF_C4109", {"MEASURE": "V", "SEVERITY_INJ": "F"}),
    "arop": ("DSD_SILC_2@DF_C1103", {"MEASURE": "AROP", "UNIT_MEASURE": "PCT_G"}),
    "net_migration": ("DF_B2400", {"POP_MOVEMENT": "M03", "SPECIFICATION": "L01"}),
    "gdp_per_inh": ("DF_E2105", {"LABELS": "L01"}),
    "gov_rev": ("DF_E3200", {"LABELS": "L016"}),
    "gov_exp": ("DF_E3200", {"LABELS": "L001"}),
}

STATEC = "STATEC – LUSTAT"
LIZ_STATEC = "Wiederverwendung mit Quellenangabe STATEC (Annahme: CC BY 4.0, prüfen)"
LIZ_OH = "CC0 (data.public.lu)"


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def lustat_holen(flow, filt):
    j = json.loads(get(LUSTAT.format(flow=flow)))
    dims = j["data"]["structures"][0]["dimensions"]["observation"]
    out = {}
    for k, v in j["data"]["dataSets"][0]["observations"].items():
        idx = list(map(int, k.split(":")))
        ok, zeit = True, None
        for i, d in enumerate(dims):
            vid = d["values"][idx[i]]["id"]
            if d["id"] == "TIME_PERIOD":
                zeit = vid
            elif d["id"] in filt and filt[d["id"]] != vid:
                ok = False
        if ok and v[0] is not None:
            out[zeit] = v[0]
    return out


def oh_holen():
    """Angebotspreis-Index (Observatoire de l'Habitat), Quartale, Euros courants."""
    import xlrd  # pip install xlrd
    meta = json.loads(get(OH_API))
    res = [r for r in meta["resources"] if "courants" in (r.get("title", "") + r["url"]).lower()]
    wb = xlrd.open_workbook(file_contents=get(res[0]["url"]))
    sh = wb.sheet_by_index(0)
    kopf = None
    for r in range(sh.nrows):
        zeile = [str(c).strip() for c in sh.row_values(r)]
        if "Trimestre" in zeile:
            kopf = r
            sp = {n: zeile.index(n) for n in zeile if n}
            break
    if kopf is None:
        raise ValueError("Kopfzeile nicht gefunden")
    spalten = ["Vente de maison", "Vente d'appartement", "Location de maison", "Location d'appartement"]
    out, jahr = {}, None
    for r in range(kopf + 1, sh.nrows):
        z = sh.row_values(r)
        if isinstance(z[sp["Année"]], float) and z[sp["Année"]]:
            jahr = str(int(z[sp["Année"]]))
        werte = [z[sp[s]] for s in spalten]
        if jahr and all(isinstance(w, float) for w in werte):
            out.setdefault(jahr, []).append([str(z[sp["Trimestre"]])] + werte)
    return out


# ---------- Ableitungen: Rohdaten -> Jahreswerte ----------

def jahr(p):
    return int(str(p)[:4])


def jahresende(roh, monat_tag="12-31"):
    """Stichtagswerte (z.B. 31.12.) -> {Jahr: Wert}; nur Werte am Stichtag."""
    return {jahr(k): v for k, v in roh.items() if str(k).endswith(monat_tag)}


def jahreswerte(roh):
    return {jahr(k): v for k, v in roh.items() if len(str(k)) == 4}


def stand_am_jahresende(roh):
    """Stufenwerte mit Gültigkeitsdatum -> gültiger Wert am 31.12."""
    out, akt = {}, None
    daten = sorted(roh.items())
    for j in range(START, datetime.date.today().year + 1):
        for k, v in daten:
            if k <= f"{j}-12-31":
                akt = v
        if akt is not None and any(k[:4] <= str(j) for k, _ in daten):
            out[j] = akt
    return out


def veraenderung(d):
    return {j: round((d[j] / d[j - 1] - 1) * 100, 2) for j in d if j - 1 in d}


def reihen_bauen(L, OH):
    R = []

    def neu(id, thema, titel, einheit, werte, quelle, lizenz, url, hinweis="", nachkomma=1):
        werte = {j: round(v, nachkomma) for j, v in sorted(werte.items()) if j >= START}
        R.append({"id": id, "thema": thema, "titel": titel, "einheit": einheit, "hinweis": hinweis,
                  "quelle": quelle, "lizenz": lizenz, "url": url,
                  "werte": [[j, v] for j, v in werte.items()]})

    lw = lambda df: LUSTAT_WEB.format(df=df)
    # Wohnen
    if OH:
        for i, (rid, t) in enumerate([("wohnpreis_wohnung", "Angebotspreise Wohnungen (Kauf)"),
                                       ("wohnpreis_haus", "Angebotspreise Häuser (Kauf)"),
                                       ("miete_wohnung", "Angebotsmieten Wohnungen")]):
            spalte = {0: 2, 1: 1, 2: 4}[i]
            werte = {int(j): sum(q[spalte] for q in qs) / len(qs) for j, qs in OH.items()}
            letzt = max(OH, key=int)
            teil = f" {letzt}: nur {len(OH[letzt])} Quartal(e)." if len(OH[letzt]) < 4 else ""
            neu(rid, "wohnen", t, "Index, 1. Quartal 2005 = 100", werte,
                "Observatoire de l'Habitat (Ministère du Logement), Angebotspreise aus Inseraten", LIZ_OH, OH_WEB,
                "Jahresdurchschnitt der Quartale, laufende Euro. Angebots-, nicht Verkaufspreise." + teil)
    neu("baugenehmigungen", "wohnen", "Genehmigte Wohnungen (Wohngebäude)", "Wohnungen",
        jahreswerte(L["permits_resid"]), STATEC, LIZ_STATEC, lw("DF_D4111"), "Reihe beginnt 2010.", 0)
    neu("fertige_wohnungen", "wohnen", "Fertiggestellte Wohnungen", "Wohnungen",
        jahreswerte(L["finished_dw"]), STATEC, LIZ_STATEC, lw("DF_D4200"), "", 0)
    # Kaufkraft / Index
    neu("inflation", "kaufkraft", "Inflation (nationaler Verbraucherpreisindex)", "% gegenüber Vorjahr",
        veraenderung(jahreswerte(L["ncpi"])), STATEC, LIZ_STATEC, lw("DSD_PRIX_CONSO@DF_E5100"),
        "Veränderung des Jahresdurchschnitts des IPCN.", 1)
    neu("indexierung", "kaufkraft", "Lohnplus durch automatische Indexierung", "% gegenüber Vorjahr",
        jahreswerte(L["indexation_var"]), STATEC, LIZ_STATEC, lw("DSD_PRIX_EMS@DF_E5200"),
        "Veränderung des durchschnittlich angewandten Indexsatzes. Jahre ohne Tranche fehlen in der Quelle.", 2)
    neu("mindestlohn", "kaufkraft", "Sozialer Mindestlohn (unqualifiziert)", "€ brutto pro Monat",
        stand_am_jahresende(L["ssm_unskilled"]), STATEC, LIZ_STATEC, lw("DF_C1201"), "Stand jeweils am 31.12.; Reihe beginnt Ende 2006.", 0)
    # Arbeit
    neu("arbeitslosenquote", "arbeit", "Arbeitslosenquote", "%", jahreswerte(L["unemp_rate"]),
        STATEC, LIZ_STATEC, lw("DF_B3100"), "Bei der ADEM gemeldete Arbeitslose im Verhältnis zur aktiven Bevölkerung.", 1)
    neu("beschaeftigung", "arbeit", "Inlandsbeschäftigung", "Tausend Personen", jahreswerte(L["domestic_emp"]),
        STATEC, LIZ_STATEC, lw("DF_B3100"), "", 1)
    neu("grenzgaenger", "mobilitaet", "Grenzgänger (Einpendler)", "Tausend Personen", jahreswerte(L["crossborder"]),
        STATEC, LIZ_STATEC, lw("DF_B3100"), "Nicht ansässige Grenzgänger, die in Luxemburg arbeiten.", 1)
    # Bevölkerung / Zuwanderung
    neu("bevoelkerung", "zuwanderung", "Einwohner", "Personen am 31.12.", jahresende(L["pop_total"]),
        STATEC, LIZ_STATEC, lw("DF_B1100"), "Bis 2015 auf Hunderter gerundet.", 0)
    pt, pm, pf = jahresende(L["pop_total"]), jahresende(L["pop_lux_m"]), jahresende(L["pop_lux_f"])
    neu("auslaenderanteil", "zuwanderung", "Anteil ausländischer Staatsangehöriger", "% der Einwohner",
        {j: (1 - (pm[j] + pf[j]) / pt[j]) * 100 for j in pt if j in pm and j in pf},
        STATEC, LIZ_STATEC, lw("DF_B1100"), "Nach Nationalität getrennte Werte erst ab 2016 in der Reihe.", 1)
    neu("nettozuwanderung", "zuwanderung", "Wanderungssaldo", "Personen", jahreswerte(L["net_migration"]),
        STATEC, LIZ_STATEC, lw("DF_B2400"), "Zuzüge minus Fortzüge.", 0)
    # Mobilität
    neu("bahn_fahrgaeste", "mobilitaet", "Fahrgäste CFL (Bahn und Bus)", "Tausend Fahrgäste", jahreswerte(L["rail_pass"]),
        STATEC, LIZ_STATEC, lw("DF_D6203"), "Seit März 2020 ist der öffentliche Transport gratis; Zählmethode kann sich dadurch geändert haben.", 0)
    neu("verkehrstote", "mobilitaet", "Verkehrstote", "Personen", jahreswerte(L["road_dead"]),
        STATEC, LIZ_STATEC, lw("DSD_ACCIDENT@DF_C4109"), "", 0)
    # Klima
    neu("co2_energie", "klima", "CO₂-Emissionen aus Energie", "Tausend Tonnen", jahreswerte(L["ghg_co2_energy"]),
        STATEC, LIZ_STATEC, lw("DF_A3206"), "Inklusive Tanktourismus (Kraftstoffverkauf an Nicht-Ansässige).", 0)
    # Soziales
    neu("armutsrisiko", "soziales", "Armutsrisikoquote", "% der Einwohner", jahreswerte(L["arop"]),
        STATEC, LIZ_STATEC, lw("DSD_SILC_2@DF_C1103"), "EU-SILC; Jahr = Erhebungsjahr. Methodenbruch 2025 möglich.", 1)
    # Staatsfinanzen
    rev, exp = jahreswerte(L["gov_rev"]), jahreswerte(L["gov_exp"])
    neu("staatssaldo", "steuern", "Finanzierungssaldo des Gesamtstaats", "Mio. €",
        {j: rev[j] - exp[j] for j in rev if j in exp}, STATEC, LIZ_STATEC, lw("DF_E3200"),
        "Einnahmen minus Ausgaben (GFS); negativ = Defizit.", 0)
    neu("bip_kopf", "steuern", "BIP pro Einwohner", "Tausend €, laufende Preise", jahreswerte(L["gdp_per_inh"]),
        STATEC, LIZ_STATEC, lw("DF_E2105"), "", 1)
    return R


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stammdaten", default="src/data/stammdaten.json")
    ap.add_argument("--ziel", default="src/site/data/statec")
    ap.add_argument("--roh", default="src/statec/rohdaten.json", help="Rohdaten-Snapshot (wird beim Abruf aktualisiert)")
    ap.add_argument("--offline", action="store_true", help="nichts abrufen, nur aus --roh ableiten")
    a = ap.parse_args()
    ziel = pathlib.Path(a.ziel)
    ziel.mkdir(parents=True, exist_ok=True)
    rohpfad = pathlib.Path(a.roh)
    rohpfad.parent.mkdir(parents=True, exist_ok=True)
    alt = json.loads(rohpfad.read_text()) if rohpfad.exists() else {"lustat": {}, "oh": {}}
    if a.offline:
        roh = alt
    else:
        roh = {"lustat": dict(alt.get("lustat", {})), "oh": alt.get("oh", {})}
        fehler = []
        for key, (flow, filt) in LUSTAT_ROH.items():
            try:
                w = lustat_holen(flow, filt)
                if w:
                    roh["lustat"][key] = w
            except Exception as e:
                fehler.append(f"{key}: {e}")
        try:
            roh["oh"] = oh_holen() or roh["oh"]
        except Exception as e:
            fehler.append(f"observatoire: {e}")
        for f in fehler:
            print("WARNUNG", f, file=sys.stderr)
        if len(fehler) > len(LUSTAT_ROH) // 2:
            sys.exit("Zu viele Quellen nicht erreichbar, nichts geschrieben.")
    rohpfad.write_text(json.dumps(roh, ensure_ascii=False, sort_keys=True, indent=0))
    sd = json.loads(pathlib.Path(a.stammdaten).read_text())
    out = {
        "stand": datetime.date.today().isoformat(),
        "hinweis": "Die Farbbänder zeigen, welche Parteien zu welchem Zeitpunkt regierten. "
                   "Das ist eine zeitliche Zuordnung, keine Aussage über Ursache und Wirkung: "
                   "Viele Entwicklungen hängen von Weltwirtschaft, EU-Recht, Gemeinden oder früheren Entscheidungen ab.",
        "parteien": sd["parteien"],
        "regierungen": REGIERUNGEN,
        "reihen": reihen_bauen(roh["lustat"], roh["oh"]),
    }
    (ziel / "reihen.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(len(out["reihen"]), "Reihen geschrieben nach", ziel / "reihen.json")
    if not a.offline:
        # Einwohner je Gemeinde (einwohner.html): läuft im selben monatlichen Workflow mit, Fehler brechen ihn nicht ab
        import subprocess
        r = subprocess.run([sys.executable, str(pathlib.Path(__file__).with_name("einwohner_import.py")), str(ziel / "einwohner.json")])
        if r.returncode:
            print("WARNUNG Einwohner-Import fehlgeschlagen, alte Datei bleibt", file=sys.stderr)


if __name__ == "__main__":
    main()
