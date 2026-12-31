# parteicheck.lu – Quellen

Branch `src` enthält die Quellen, `main` die gebaute Seite (Plesk deployt `main` nach /httpdocs).

- `src/data/` – manuell gepflegte Daten: Parteien, Legislaturen, Themen, Programmquellen, Positionen (Zitate)
- `src/template.html` – Seite; `src/build.py <ziel>` baut index.html
- `pipeline/import_chd.py <ziel>/data/chd` – lädt Chamber-Open-Data (data.public.lu, CC0)
- `src/site/` – zusätzliche statische Dateien, werden 1:1 nach `main` kopiert
- `src/site/stemmcheck.html` + `src/site/data/kompass/thesen.json` – Stëmmcheck (Wahlkompass): kuratierte Thesen mit verknüpften Chamber-Abstimmungen (datum+code, optional ergebnis) und Programmpositionen; neue strittige Gesetzesabstimmungen der letzten 12 Monate kommen im Browser automatisch dazu

Täglicher Lauf: `.github/workflows/daily.yml` auf `main`.
- `src/site/doppelte-fragen.html` + `data/chd/doppelte_fragen.json`: gleiche Fragen erneut gestellt (Règlement Art. 79 (5)). `pipeline/doppelte_fragen.py` läuft täglich in `import_chd.py` und vergleicht die Fragetexte ab 2018; von Hand gelesene Paare in `src/data/doppelte_fragen.json`, neue ungelesene listet `--kandidaten`
- `src/site/petitionen.html` + `pipeline/petitionen_import.py`: Petitionen von petitiounen.lu (täglich) und Open Data; Anliegen-Gruppen in `src/data/petitionen_anliegen.json`; Namen der Einreicher in `data/chd/petitionen_namen.json`, auf Wunsch ausblenden über `src/data/petitionen_ohne_namen.json`
- checki (KI-Chat): `src/site/checki.js|css|php`, `checki-avatar.svg`; `src/checki_korpus.py` baut beim Build den Suchkorpus `data/checki/*.tsv`. API-Schlüssel nur auf dem Server in `private/checki-config.php` (Vorlage `src/checki-config.beispiel.php`). Statistik ohne Wortlaut unter `/intern/`.
