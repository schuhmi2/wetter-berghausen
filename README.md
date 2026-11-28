# Wetter Berghausen

Mobilfreundliche Ansicht der Wetterstation **Berghausen (372 m), 56370** von
[Agrarmeteorologie Rheinland-Pfalz](https://www.wetter.rlp.de/Internet/AM/NotesAM.nsf/cc619a07ed6c4634c1257800003dca56/f9b5d50ea980d26cc1257171002e8a41?OpenDocument&TableRow=2.0),
gehostet auf GitHub Pages: <https://schuhmi2.github.io/wetter-berghausen/>

Angezeigt werden nur:

- **Aktuell** – neuester 5-Minuten-Wert plus Stundenwerte (gefühlte Temperatur, Bodentemperatur 5 cm, Bft, Strahlung)
- **Niederschlag** – heute (Summe ab 0 Uhr) und gestern (Tagessumme der Station)
- **Vorhersage** – 7-Tage-Vorhersage der Station (meteoblue)
- **5-Min** – rollierende 24 Stunden (Temperatur, Regen, Wind, Luftfeuchte + Tabelle)

## Funktionsweise

```
GitHub Actions (alle 15 Min.)            GitHub Pages
scripts/fetch_weather.py  ── 4 Abrufe ─▶ site/ + data/weather.json ─▶ Browser
```

- Die Stationsseite lädt ihre Daten per iframe von `dlr-web-daten1.aspdienste.de`.
  Der Collector ruft genau diese vier Seiten ab (Aktuell `wetterakt.pl`, Vorhersage
  `wetterprog_meteo.pl`, 5-Min `wetter.min5.pl?hh=24`, Tageswerte `wetter.dd.pl`),
  mit 10 s Pause dazwischen und höchstens einem verzögerten Wiederholversuch bei HTTP 429 – also ca. 16 Anfragen pro Stunde, unabhängig von der Besucherzahl.
- Besucher laden nur die statische Seite und `data/weather.json` von GitHub Pages;
  die Station wird nie vom Browser aus angefragt. Die Seite lädt die JSON alle 5 Minuten neu.
- Schlägt ein Abruf fehl (z. B. HTTP 429), bleibt der zuletzt veröffentlichte Stand dieses
  Bereichs erhalten und wird auf der Seite als **veraltet** markiert. Fehlende Werte werden
  nie als 0 angezeigt.
- Zeiten der Station sind MEZ (UTC+1, ganzjährig); angezeigt wird Ortszeit Europe/Berlin.

## Entwicklung

Nur Python-Standardbibliothek, kein Build-Schritt.

```sh
python -m unittest discover -s tests          # Parser-Tests mit gespeicherten Originalseiten
python scripts/fetch_weather.py --out site/data/weather.json   # echte Daten abrufen
python -m http.server -d site 8000            # Vorschau auf http://localhost:8000
```

Manuell aktualisieren: Actions → *Wetterdaten & Pages* → *Run workflow*.

## Hinweise

- Geplante GitHub-Actions-Läufe können sich verzögern; „alle 15 Minuten“ ist ein Richtwert.
  Die Seite zeigt an, wann zuletzt aktualisiert wurde, und warnt bei Verzögerungen.
- In öffentlichen Repositories deaktiviert GitHub geplante Workflows nach 60 Tagen ohne
  Repository-Aktivität. Dann unter Actions den Workflow wieder aktivieren.
- Ändert der Anbieter das Seitenformat, schlägt der betroffene Bereich sichtbar fehl;
  die Tests in `tests/fixtures` zeigen das erwartete Format.

Daten: Agrarmeteorologie Rheinland-Pfalz – alle Angaben ohne Gewähr.
