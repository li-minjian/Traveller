# Google Routes Transit Service

Der Google Routes Transit Service setzt den Vertrag aus [`contract/openapi.yaml`](../../contract/openapi.yaml) (Version 1.1) für den öffentlichen Nahverkehr um (`service_id: transit`). Er fragt die Google Routes API nach Verbindungen mit Bus, Bahn, Tram, U-Bahn und Fähre und liefert sie mit den Fußwegen und dem Streckenverlauf für die Karte. Er läuft als eigenständiger Docker-Service.

## Aufbau

```text
POST /api/v1/journey-searches/
   │
   ▼
Transit Request  ──►  Adapter (Google Routes)  ──►  Response
```

**Transit Request** (`src/transit_request/`)
Nimmt die Anfrage an und prüft sie, ruft den Adapter mit einem Timeout von 8 s auf und baut die Antwort. Verbindungen, die nach `departure_before` abfahren (ohne Angabe: 24 Stunden nach `departure_after`), werden verworfen.

**Adapter** (`src/adapters/google_routes/`)
Stellt genau eine Anfrage an `computeRoutes` (`travelMode: TRANSIT`, mit Alternativen (bei Nahverkehr bis zu 6), Linie in hoher Qualität) und wandelt die Antwort in das Format des Vertrags um (`convert.py`, Polylines in `polyline.py`).

## Starten und testen

```sh
cd domain-services/services/google-routes-transit-service
docker build -t google-routes-transit-service .
docker run -d --name google-routes-transit-service -p 8102:8000 --env-file ../../../.env google-routes-transit-service

curl -s localhost:8102/health
curl -s -X POST localhost:8102/api/v1/journey-searches/ -H 'Content-Type: application/json' -d '{
  "origin_id": "berlin", "destination_id": "berlin",
  "origin_coordinates": {"latitude": 52.5251, "longitude": 13.3694},
  "destination_coordinates": {"latitude": 52.5117, "longitude": 13.3897},
  "departure_after": "2026-12-15T08:00:00+01:00"
}'

docker rm -f google-routes-transit-service
```

Im Browser zeigt http://localhost:8102/docs eine Testseite für die API.

## Request und Response

- Gesucht wird zwischen `origin_coordinates` und `destination_coordinates`. `origin_id`/`destination_id` sind optional und stehen nur am ersten und letzten Stop als `location_id`, unterwegs ist sie `null`.
- **Eine Google-Route = eine Journey.** Jede Fahrt ist ein Leg (`train`: Bahn, S-Bahn, U-Bahn, Tram; `bus`; `ferry`), aufeinanderfolgende Fußwege sind ein `walk`-Leg. Routen nur zu Fuß werden verworfen.
- `service_number` ist die Linie (`S5`, `U6`, `M85`), `operator` das Verkehrsunternehmen.
- Jedes Leg hat `geometry` (`[latitude, longitude]`, höchstens 500 Punkte) und Stops mit Koordinaten.
- Zeiten im Offset von `departure_after`. Ein Fußweg vor der ersten Fahrt endet, wenn sie abfährt; jeder andere beginnt mit der Ankunft der vorigen Fahrt.
- Fahrpreis von Google (`transitFare`) als Offer pro Person mit `is_price_estimate: true`; ohne Fahrpreis `offers: null`.

| `status` | Bedeutung |
| --- | --- |
| `success` | Verbindungen gefunden |
| `no_results` | Google kennt keine Verbindung |
| `unavailable` | Aufruf gescheitert (`partial` gibt es nicht, weil es nur einen Anbieter gibt) |

Fehlercodes: `authentication_failed` (Key ungültig), `rate_limited`, `provider_unavailable`, `timeout` (nach 8 s), `invalid_provider_response`, `internal_error`.

## Google Routes

- Eine Anfrage pro Suche. Eine gewählte Route lässt sich nicht nachträglich genauer abfragen, deshalb kommt die Linie gleich in hoher Qualität.
- Die Field Mask bestimmt die Kosten und enthält nur, was in die Antwort eingeht (`FIELD_MASK` in `adapter.py`).
- Liegt `departure_after` in der Vergangenheit, wird ab jetzt gesucht, weil Google vergangene Zeiten ablehnt.
- Kein Caching, keine Wiederholungen.

## Konfiguration

| Variable | Standard |
| --- | --- |
| `GOOGLE_MAPS_API_KEY` | – (Pflicht, ohne Key startet der Service nicht) |

### API Key

1. **API freischalten:** Unter *APIs & Dienste → Bibliothek* nach **Routes API** suchen und auf *Aktivieren* klicken. Die ältere *Directions API* ist eine andere API und hier nicht gemeint.
2. **Key erzeugen:** Unter *APIs & Dienste → Anmeldedaten → Anmeldedaten erstellen → API-Schlüssel* wählen.
3. **Key einschränken (empfohlen):** Den Key öffnen und unter *API-Einschränkungen* nur die **Routes API** erlauben. Eine Einschränkung nach Website oder App passt hier nicht, weil der Service den Key vom Server aus nutzt.

## Entwicklung

```sh
python3 -m unittest -v      # Tests, ohne Netz und ohne Key
```

Die Tests nutzen Google-Antworten aus `tests/fixtures/`. Sie sind im Format der Routes API nachgebaut (Berlin Hbf → Stadtmitte: S5 und U6 mit Fahrpreis, Bus ohne Fahrpreis, eine Route nur zu Fuß) und sollten durch echte Aufzeichnungen ersetzt werden, sobald ein Key vorhanden ist. Mit `jsonschema` und `pyyaml` prüfen die Tests die Antworten zusätzlich gegen `contract/openapi.yaml`, die Tests der HTTP-Schicht laufen nur mit `fastapi` und `httpx`.
