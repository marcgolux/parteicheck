# parteicheck.lu – Quellen

Branch `src` enthält die Quellen, `main` die gebaute Seite (Plesk deployt `main` nach /httpdocs).

- `src/data/` – manuell gepflegte Daten: Parteien, Legislaturen, Themen, Programmquellen, Positionen (Zitate)
- `src/template.html` – Seite; `src/build.py <ziel>` baut index.html
- `pipeline/import_chd.py <ziel>/data/chd` – lädt Chamber-Open-Data (data.public.lu, CC0)
- `src/site/` – zusätzliche statische Dateien, werden 1:1 nach `main` kopiert

Täglicher Lauf: `.github/workflows/daily.yml` auf `main`.
