# Wetter Berghausen

Mobilfreundliche Ansicht der Wetterstation **Berghausen (372 m), 56370** von
[Agrarmeteorologie Rheinland-Pfalz](https://www.wetter.rlp.de/Internet/AM/NotesAM.nsf/cc619a07ed6c4634c1257800003dca56/f9b5d50ea980d26cc1257171002e8a41?OpenDocument&TableRow=2.0),
gehostet auf GitHub Pages: <https://schuhmi2.github.io/wetter-berghausen/>

Angezeigt werden nur:

- **Aktuell** – neuester 5-Minuten-Wert plus Stundenwerte (gefühlte Temperatur, Bodentemperatur 5 cm, Bft, Strahlung)
- **Niederschlag** – heute (Summe ab 0 Uhr) und gestern (Tagessumme der Station)
- **Vorhersage** – 7-Tage-Vorhersage der Station (meteoblue)
- **5-Min** – rollierende 24 Stunden (Temperatur, Regen, Wind, Luftfeuchte + Tabelle)

Die Diagramme zeigen beim Tippen oder Klicken den Messwert und Zeitpunkt. Mit den
Pfeiltasten lässt sich der gewählte Messpunkt ändern. Die Bodentemperatur ist ein
Stundenwert; der zugehörige Zeitpunkt steht auf der Kachel.

## Funktionsweise

```
Cloudflare Durable Object (alle 5 Min.) ── 4 Stationsabrufe ─▶ gespeicherte weather.json
                                                                      │
GitHub Pages (nur Website, Deployment bei Codeänderungen) ─▶ Browser ───┘
```

- Die Stationsseite lädt ihre Daten per iframe von `dlr-web-daten1.aspdienste.de`.
  Ein Cloudflare Python Worker mit einem einzigen SQLite-backed Durable Object
  ruft genau diese vier Seiten ab (Aktuell `wetterakt.pl`, Vorhersage
  `wetterprog_meteo.pl`, 5-Min `wetter.min5.pl?hh=24`, Tageswerte `wetter.dd.pl`),
  mit 10 s Pause dazwischen und höchstens einem verzögerten Wiederholversuch bei HTTP 429.
  Die automatische Aktualisierung läuft alle 5 Minuten (ca. 48 Anfragen/Stunde),
  unabhängig von der Besucherzahl. Persistente Alarme aktualisieren den gemeinsamen
  Datenstand auch ohne Besucher. Der nächste Alarm wird vor dem Abruf gespeichert.
- Besucher laden die statische Website von GitHub Pages und die JSON vom Worker.
  Die Station wird nie vom Browser aus angefragt: Sie erlaubt keine lesbaren
  Cross-Origin-Abrufe von GitHub Pages. Der Worker erlaubt die konfigurierte Pages-Origin.
  Sichtbare Tabs laden die JSON jede Minute neu; beim Zurückkehren in ein Tab sofort.
  Altersanzeigen und die 20-Minuten-Warnung werden ebenfalls jede Minute aktualisiert.
- Es gibt keine geplanten GitHub-Actions-Läufe mehr. Ein Datenupdate benötigt weder
  einen Git-Commit noch ein Pages-Deployment. `generated_at` ist die Zeit der Sammlung,
  nicht des Website-Builds; erfolgreiche Abschnittszeitstempel bleiben bei Fehlern erhalten.
- Für neue Funktionen muss ein bereits geöffnetes Browser-Tab neu geladen werden.
  Versions-URLs verhindern, dass danach alte JavaScript- oder CSS-Dateien verwendet werden.
- Schlägt ein Abruf fehl (z. B. HTTP 429), bleibt der zuletzt veröffentlichte Stand dieses
  Bereichs erhalten und wird auf der Seite als **veraltet** markiert. Fehlende Werte werden
  nie als 0 angezeigt.
- Ein API-Ausfall lässt die zuletzt angezeigten Werte stehen, mit sichtbarer Fehlermeldung.
  Vor der ersten Sammlung antwortet die API ausdrücklich mit HTTP 503 und `Retry-After: 60`.
  Browser-Anfragen haben ein 15-Sekunden-Limit; Stationsanfragen einschließlich Antworttext
  ein 30-Sekunden-Limit. Gleichzeitige Besucher lösen keine zusätzlichen Sammlungen aus.
- Zeiten der Station sind MEZ (UTC+1, ganzjährig); angezeigt wird Ortszeit Europe/Berlin.

## Einrichtung

Die Migration benötigt ein Cloudflare-Konto. **Zuerst den Datendienst bereitstellen und
prüfen, erst danach die Website auf den neuen Endpoint umstellen.** Die Pages-Pipeline
bricht ohne konfigurierte Live-Adresse bewusst ab, statt alte Deployment-Daten anzuzeigen.

1. Im Cloudflare-Dashboard unter **My Profile → API Tokens** ein Token mit der Vorlage
   **Edit Cloudflare Workers** erstellen und die **Account ID** (Workers-Übersicht) kopieren.
   Beim ersten Mal unter **Workers & Pages** eine `workers.dev`-Subdomain anlegen.
2. Im GitHub-Repository unter **Settings → Secrets and variables → Actions → Secrets**
   `CLOUDFLARE_API_TOKEN` und `CLOUDFLARE_ACCOUNT_ID` anlegen. Dann den Workflow
   **Datendienst (Cloudflare Worker) → Run workflow** starten. Er testet, deployt mit
   `uv run pywrangler deploy` den Worker `wetter-berghausen-data` samt SQLite-backed
   Durable Object (`wrangler.jsonc`), ruft den Endpoint auf, bis der erste Snapshot da ist,
   und zeigt die Adresse in der Job-Zusammenfassung. Danach deployt er nur noch bei
   Änderungen am Dienstcode. Es ist kein eigener Domainname erforderlich.

   Alternativ lokal: Python, [uv](https://docs.astral.sh/uv/) und Node.js installieren,
   `uv sync`, `uv run pywrangler login`, `uv run pywrangler deploy`, anschließend die
   ausgegebene `https://…workers.dev/weather.json` aufrufen (zunächst ist HTTP 503 normal).
3. Der erste Aufruf initialisiert den gemeinsamen Cache und seinen Alarm. Danach laufen
   Alarme selbstständig alle fünf Minuten weiter. Ein späterer API-Aufruf repariert einen
   fehlenden Alarm unter Beachtung des gemeinsamen Fünf-Minuten-Abstands.
4. Den Dienst mit der Pages-Origin prüfen, beispielsweise:

   ```sh
   curl -i -H "Origin: https://schuhmi2.github.io" https://YOUR-WORKER.workers.dev/weather.json
   ```

   Erwartet werden HTTP 200, `Access-Control-Allow-Origin: https://schuhmi2.github.io`,
   `Cache-Control: no-store`, echte Stationszeitstempel und aktuelle Abschnittsstatus.
   Ohne Besucher erneut prüfen, ob sich die Sammlung nach fünf Minuten aktualisiert.
5. Im GitHub-Repository unter **Settings → Secrets and variables → Actions → Variables**
   die öffentliche Variable `WEATHER_API_URL` auf diese vollständige HTTPS-Adresse setzen.
   Die Adresse muss auf `/weather.json` enden, ohne Zugangsdaten oder Query-Parameter.
   Danach einmal **Website & Pages → Run workflow** ausführen beziehungsweise diese
   Codeänderung deployen. Der Workflow erstellt und versioniert `site/config.js`.

Der Datendienst wird nur bei Änderungen seines Codes erneut deployt. Im Cloudflare-Dashboard
lassen sich seine Logs, Fehler, CPU-Zeit und Verbrauch prüfen. Die freie Stufe unterstützt
[SQLite-backed Durable Objects](https://developers.cloudflare.com/durable-objects/platform/pricing/),
hat aber unter anderem Limits von 100.000 Requests und 13.000 GB-s Object-Laufzeit pro Tag.
Die eigentliche Sammlung läuft im Durable Object, nicht im kurzen HTTP-Handler.
Freie Kapazität, Runtime-Ressourcen und erfolgreiche Abrufe aus Cloudflares Netzwerk müssen
am bereitgestellten Dienst geprüft werden; ein kostenloses Verfügbarkeits-SLA gibt es nicht.
Bei Limits oder HTTP 403/429 in den Logs keine aggressiveren Abrufe konfigurieren.

`PAGES_ORIGIN` in `wrangler.jsonc` muss zur Website-Origin passen, nicht zu ihrem Unterpfad.
Ein anderer Origin wird abgewiesen; die API ist kein allgemeiner Proxy und besitzt keinen
öffentlichen Refresh-Endpunkt.

## Entwicklung

Python-Standardbibliothek und Node.js für die Tests, kein Framework-Build für die Website.
Die ursprüngliche lokale Collector-CLI und die HTML-Fixtures bleiben erhalten.

```sh
python -m unittest discover -s tests          # Parser-Tests mit gespeicherten Originalseiten
node --test tests/test_charts.js tests/test_live_data.js  # Diagramme, Polling, Alterswarnung
python scripts/fetch_weather.py --out site/data/weather.json   # echte Daten abrufen
uv run pywrangler dev --ip 127.0.0.1 --port 8787 --var PAGES_ORIGIN:http://127.0.0.1:8000
python -m http.server -d site 8000 --bind 127.0.0.1
```

Für die lokale Vorschau in `site/config.js` die Adresse
`http://127.0.0.1:8787/weather.json` setzen, ohne diese lokale Änderung zu committen.
Die Website unter `http://127.0.0.1:8000` öffnen. Der lokale Worker speichert seinen Cache
in `.wrangler/`; auch hier kann der erste Aufruf zunächst HTTP 503 liefern.
Die API-/Alarm-Unit-Tests verwenden gemockte Runtime-Bindings, keine Cloudflare-Zugangsdaten.
Für den lokalen CLI-Export den Ausgabeordner `site/data` vorher anlegen; die Website
liest diese Datei nicht mehr automatisch.

## Hinweise

- Die Seite zeigt getrennt den letzten Abruf, die letzte Messung und die Veröffentlichung
  der Stationsseite. Nach zehn Minuten ohne neue Sammlung wird die Aktualisierung als
  verzögert markiert; eine erfolgreiche Sammlung macht alte Messungen nicht frisch.
- Laut [FAQ des Anbieters](https://www.wetter.rlp.de/Agrarmeteorologie/Service/Haeufige-Fragen-FAQ/WieoftwirddasAngebotaktualisiert)
  werden Stationsdaten normalerweise alle 10 Minuten, im Winter aber nur dreimal pro Stunde
  veröffentlicht. Ein erfolgreicher Abruf garantiert deshalb keine neue Messung. Die 5-Minuten-
  Abfragen sorgen dafür, dass ein veröffentlichter Wert bei einem planmäßigen Lauf zeitnah
  übernommen wird; die Quelle selbst kann im Winter trotzdem bis zu 20 Minuten zwischen
  Aktualisierungen benötigen. **Messwerte über 20 Minuten werden als veraltet angezeigt.**
  Dies ist ein Frischeziel, keine Garantie: Veröffentlichungsverzug, Sammlung und
  Browser-Polling kommen zum tatsächlichen Messwertalter hinzu. Stundenwerte und
  Vorhersagen behalten ihre eigene zeitliche Auflösung; es wird keine andere Station
  oder Modelltemperatur als Ersatz für die Berghausener Messung ausgegeben.
- Ändert der Anbieter das Seitenformat, schlägt der betroffene Bereich sichtbar fehl;
  die Tests in `tests/fixtures` zeigen das erwartete Format.

Daten: Agrarmeteorologie Rheinland-Pfalz – alle Angaben ohne Gewähr.
