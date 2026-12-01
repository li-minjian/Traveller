# Places Service

> Versuch auf dem Testbranch `feature/experiment-places`. Noch nicht mit dem Team abgestimmt und ohne Eintrag im DS1-Vertrag; der Vertrag beschreibt bisher nur Verkehrsmittel.

Der Places Service liefert Sehenswürdigkeiten und Restaurants rund um einen Punkt. Er ist wie der Flight Service ein eigener Docker-Service, der fremde Quellen kapselt. Er braucht **keinen Token und kein Konto**.

```text
POST /api/v1/place-searches/
   │
   ▼
Photon (was liegt in der Nähe?)  ──►  OpenStreetMap-API (Details)  ──►  Wikidata (wie bekannt?)  ──►  Wikipedia (Text, Bild)
```

| Quelle | Wozu | Schnittstelle |
| --- | --- | --- |
| Photon | Orte mit einem bestimmten Tag rund um einen Punkt, nächste zuerst (höchstens 50 je Anfrage) | `photon.komoot.io/reverse` |
| OpenStreetMap-API | Tags der gefundenen Orte: Küche, Öffnungszeiten, Website, Eintritt, Wikidata-ID | `api.openstreetmap.org/api/0.6/nodes.json` |
| Wikidata | Zahl der Wikipedia-Sprachen mit einem Artikel, Name und Kurzbeschreibung | `wikidata.org/w/api.php` (`wbgetentities`) |
| Wikipedia | die ersten zwei Sätze und ein Vorschaubild, für mehrere Artikel in einem Aufruf | `<sprache>.wikipedia.org/w/api.php` |

Restaurants brauchen nur die ersten beiden Quellen. Eine Suche dauert mit allen vier Quellen etwa 2 bis 4 Sekunden; Antworten bleiben 6 Stunden im Speicher.

## Was die Daten können und was nicht

- **Sehenswürdigkeiten** sind nach Bekanntheit sortiert. „Bekannt“ heißt: in vielen Wikipedia-Sprachen beschrieben (`popularity`). Das Castelo de São Jorge hat 30, ein kleines Museum 4.
- **Restaurants** sind nach Entfernung sortiert. **Bewertungen gibt es nicht.** Der Service sagt deshalb nie „gut“ oder „am besten“.
- **Unterkünfte** (Hotels, Hostels, Pensionen, Apartments) sind nach Entfernung sortiert. **Zimmerpreise und freie Zimmer gibt es nicht.** `stars` ist bei etwa einem Fünftel eingetragen, eine Website bei gut der Hälfte.
- **Öffnungszeiten** stehen in der Schreibweise von OpenStreetMap (`Tu-Su 10:00-18:00`) und fehlen bei etwa zwei Dritteln der Orte.
- **Eintritt:** `fee` sagt, ob es etwas kostet, `charge` nennt den Betrag, wenn ihn jemand eingetragen hat. Beides fehlt oft.
- Photon liefert die 50 nächsten Orte je Anfrage. In einer dichten Innenstadt ist das ein Umkreis von wenigen hundert Metern, kein Überblick über die ganze Stadt.

## Starten und testen

```sh
cd domain-services/services/places-service
docker build -t places-service .
docker run -d --name places-service -p 8102:8000 places-service

curl -s localhost:8102/health
curl -s -X POST localhost:8102/api/v1/place-searches/ -H 'Content-Type: application/json' -d '{
  "kind": "sights", "center": {"latitude": 38.7103, "longitude": -9.1369}, "limit": 5
}'

docker rm -f places-service
```

Mit `docker compose up` startet der Service zusammen mit allen anderen (Port 8102). Im Browser zeigt http://localhost:8102/docs eine Testseite.

## Request und Response

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `kind` | ja | `sights`, `restaurants` oder `accommodation` |
| `center` | ja | `{"latitude", "longitude"}` |
| `radius_km` | nein | Standard 3 (Sehenswürdigkeiten), 1 (Restaurants) oder 1,5 (Unterkünfte), höchstens 20 |
| `limit` | nein | Standard 8, höchstens 20 |
| `language` | nein | `de` (Standard) oder `en`; gibt es keinen Artikel in der Sprache, kommt der englische |
| `cuisine` | nein | nur Restaurants, z. B. `italian`; passt auf Küche oder Namen |
| `category` | nein | nur Unterkünfte: `hotel`, `hostel`, `guest_house` oder `apartment`; ohne Angabe alle Arten |

Ein Ort in der Antwort hat `id`, `kind` (`sight`, `restaurant` oder `accommodation`), `name`, `category`, `coordinates`, `distance_m`, `address`, `description`, `image_url`, `wikipedia_url`, `website`, `phone`, `opening_hours`, `fee`, `charge`, `cuisine`, `popularity`, `stars` und `sources`. Alles außer `id`, `kind`, `name`, `coordinates` und `distance_m` kann `null` sein.

| `status` | Bedeutung |
| --- | --- |
| `success` | Orte gefunden, alle Quellen haben geantwortet |
| `no_results` | alle Quellen haben geantwortet, nichts gefunden |
| `partial` | Orte gefunden, aber eine Quelle für die Details ist ausgefallen (steht in `errors`) |
| `unavailable` | schon die Liste der Orte ließ sich nicht laden |
| `invalid_request` | HTTP 400, die falschen Felder stehen in `errors[0].fields` |

`attribution` nennt die Lizenzen: Orte © OpenStreetMap-Mitwirkende (ODbL), Texte und Bilder aus Wikipedia und Wikimedia Commons. Wer die Daten anzeigt, muss das dazuschreiben.

## Konfiguration

Nichts ist Pflicht.

| Variable | Standard | Bedeutung |
| --- | --- | --- |
| `PLACES_SOURCE` | `live` | `sample` liefert erfundene Orte ohne Netz, für Tests und den CI-Stack |
| `PLACES_USER_AGENT` | `traveller-prototype/0.1` | Name, mit dem sich der Service bei den Quellen meldet |
| `PLACES_CACHE_SECONDS` | `21600` | wie lange eine Antwort im Speicher bleibt |

## Fair bleiben

Alle vier Quellen sind kostenlose Dienste und für ein Studienprojekt mit wenigen Anfragen gedacht. Die OpenStreetMap-API und Photon bitten ausdrücklich um einen erkennbaren `User-Agent` und um wenige Anfragen; deshalb der Zwischenspeicher. Für mehr Last bräuchte es eigene Kopien der Daten oder einen Dienst wie OpenTripMap (kostenloses Konto, 5.000 Anfragen pro Tag, nur nicht-kommerziell), der sich als weitere Quelle neben `sources/` einhängen ließe.

## Entwicklung

```sh
python3 -m unittest      # Tests, ohne Netz
```

Die Tests ersetzen den HTTP-Aufruf durch aufgezeichnete Antworten (`tests/helpers.py`). Die Tests der HTTP-Schicht laufen nur mit `fastapi` und `httpx`.

| Pfad | Inhalt |
| --- | --- |
| `src/main.py` | FastAPI-App, `/health`, `/api/v1/place-searches/` |
| `src/places/request.py` | Prüfung der Anfrage |
| `src/places/search.py` | Ablauf der Suche, Reihenfolge, Zwischenspeicher, Status |
| `src/places/sample.py` | erfundene Orte für `PLACES_SOURCE=sample` |
| `src/sources/` | je Quelle eine Datei; `base.py` enthält den HTTP-Aufruf und die Fehler |
