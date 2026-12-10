# parteicheck.lu – Quellen

Branch `src` enthält die Quellen, `main` die gebaute Seite (Plesk deployt `main` nach /httpdocs).

- `src/data/` – manuell gepflegte Daten: Parteien, Legislaturen, Themen, Programmquellen, Positionen (Zitate)
- `src/template.html` – Seite; `src/build.py <ziel>` baut index.html
- `pipeline/import_chd.py <ziel>/data/chd` – lädt Chamber-Open-Data (data.public.lu, CC0)
- `src/site/` – zusätzliche statische Dateien, werden 1:1 nach `main` kopiert
- `src/site/stemmcheck.html` + `src/site/data/kompass/thesen.json` – Stëmmcheck (Wahlkompass): kuratierte Thesen mit verknüpften Chamber-Abstimmungen (datum+code, optional ergebnis) und Programmpositionen; neue strittige Gesetzesabstimmungen der letzten 12 Monate kommen im Browser automatisch dazu

Täglicher Lauf: `.github/workflows/daily.yml` auf `main`.
