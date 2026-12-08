# Journey Planner: Komponenten und Routenrechner

Der Journey Planner war bis #188 ein Block: Flugsuche, Adresssuche, Fahrplan, Taxi-Schätzung und Ortssuche steckten als „Provider“ in `journey-planner/planner/providers/` und waren nur über die Planner-Endpunkte zu erreichen. Jetzt ist jede Fähigkeit eine eigene **Komponente** mit typisierten Ein- und Ausgaben, die man ohne Django aufrufen und testen kann. Der **Routenrechner** kombiniert sie nur noch über fachliche Schnittstellen.

```
journey-planner/
├── components/                 Fähigkeiten, ohne Django, je mit Tests
│   ├── geo.py, routes.py       Point, distance_km; Stop/Leg/Route, make_route
│   ├── errors.py               SourceUnavailable: die Quelle hat nicht geantwortet
│   ├── cities/                 bekannte Städte, Flughäfen, Terminals
│   ├── geocoding/              Adresse → Koordinaten (Photon, Demo)
│   ├── transit/                Fahrplanverbindungen (Transitous) und Normalisierung
│   ├── taxi/                   Taxi als Schätzung (Formel)
│   ├── places/                 Orte über den Places Service (oder Demo)
│   └── flights/                Flüge einer Richtung (Flight Service, Demo, Fallback)
└── planner/                    Routenrechner, HTTP, Konfiguration
    ├── ports.py                was der Routenrechner von den Komponenten braucht
    ├── service.py              Flüge: Paare bilden, Budget und Umstiege prüfen, sortieren
    ├── local_ways.py           Wege vor Ort: Fahrplan, Taxi, Fußweg kombinieren und ordnen
    ├── providers/              Auswahl aus den Settings + alte Importpfade (Adapter)
    ├── views.py                alte Endpunkte, antworten aus denselben Komponenten
    └── component_views.py      /components/*: jede Komponente einzeln über HTTP
```

## Bestandsaufnahme

Stand vor dem Umbau (Commit `5c78f6b`) und wo die Fähigkeit jetzt lebt.

| Fähigkeit | Einstieg vorher | Aufrufer | Daten / Quelle | Jetzt | Eigenständig | Tests |
| --- | --- | --- | --- | --- | --- | --- |
| Routenrechner Flüge (Paare, Budget, Umstiege, sortieren, höchstens 5) | `planner/service.py` `plan()` | `POST /plan` ← `PlannerClient.plan()` (Backend) | Flugquellen | unverändert `planner/service.py`, Quellen über `FlightSource` | – | `planner/tests.py`, `test_flight_service.py` |
| Routenrechner Wege vor Ort (kombinieren, Zeitfenster prüfen, ordnen, Standardweg) | `providers/local_routes.py` `EstimateRoutes`, `TransitousRoutes`, `_ranked` | `POST /local-route` ← `PlannerClient.local_routes()` | Fahrplan, Taxi, Fußweg | `planner/local_ways.py` `LocalRouter` über `planner/ports.py` | – | `planner/test_local.py` |
| Geocoding | `providers/geocoding.py` | `POST /geocode` ← `PlannerClient.geocode()`; MCP-Tool `find_location` | Photon, Demo | `components/geocoding/` | `POST /components/geocoding` | `components/geocoding/test_geocoding.py` |
| Fahrplan (Transit) | `TransitousRoutes._ask`, `_itinerary`, `_walk` in `local_routes.py` | `POST /local-route` | Transitous (MOTIS) | `components/transit/` `TransitousClient` | `POST /components/transit` | `components/transit/test_transit.py` |
| Taxi | Zweig `mode == "taxi"` in `EstimateRoutes.estimate` | `POST /local-route` | Formel (keine Quelle) | `components/taxi/` `FormulaTaxi` | `POST /components/taxi` | `components/taxi/test_taxi.py` |
| Orte | `providers/place_search.py` | `POST /place-search` ← `PlannerClient.place_search()` | Places Service, Demo | `components/places/` | `POST /components/places` | `components/places/test_places.py` |
| Flüge | `providers/dummy_flights.py`, `flight_service.py`, `base.py`, Auswahl in `providers/__init__.py` | `POST /plan`, `GET /places` | Flight Service, Demo | `components/flights/` | `POST /components/flights` | `components/flights/test_flights.py` |
| Städte, Flughäfen, Terminals | `PLACES` in `dummy_flights.py`, `providers/hubs.py` | Demo-Flüge, Flight-Service-Client, Weg zum Terminal | Tabellen im Code | `components/cities/` | – (wie bisher `GET /places`) | `components/cities/test_cities.py` |

Git sieht die Umzüge als Umbenennungen: `hubs.py → components/cities/airports.py`, `geocoding.py → components/geocoding/sources.py`, `local_routes.py → components/transit/transitous.py`, `place_search.py → components/places/client.py`, `dummy_flights.py → components/flights/demo.py`, `flight_service.py → components/flights/service_client.py`. `git log --follow` zeigt die Geschichte.

## Aufrufwege

Der geführte Chat ruft dieselben Endpunkte wie vorher; nur hinter dem Endpunkt hat sich etwas geändert.

```
Weg zum Flughafen
  backend agent/main_agent.py → PlannerClient.local_routes()        backend/agent/planner_client.py
  → POST /local-route → LocalRouteView                              planner/views.py
  → get_local_routes()                                              planner/providers/__init__.py
  → LocalRouter.options()                                           planner/local_ways.py
      → TransitousClient.search(TransitQuery)                       components/transit/transitous.py
      → FormulaTaxi.estimate(TaxiQuery)                             components/taxi/__init__.py
      → Fußweg aus der Antwort von Transitous oder als Schätzung

Flüge
  PlannerClient.plan() → POST /plan → PlanView → plan(request, get_providers())   planner/service.py
  → flight_sources(FLIGHT_PROVIDER)                                 components/flights/__init__.py
      → FlightServiceProvider | DummyFlightProvider | FallbackFlightProvider

Adresse
  PlannerClient.geocode() / MCP find_location → POST /geocode → GeocodeView
  → get_geocoder().search(GeocodeQuery)                             components/geocoding/sources.py

Orte
  PlannerClient.place_search() → POST /place-search → PlaceSearchView
  → get_places().find(PlaceQuery)                                   components/places/client.py → Places Service
```

Jede Komponente einzeln, ohne Routenrechner:

```sh
# ohne Django und ohne Netz
cd journey-planner && python3 -m unittest discover -s components -t .

# über HTTP im laufenden Stack (Planner auf Port 8001)
curl -s localhost:8001/components
curl -s -X POST localhost:8001/components/taxi -H 'Content-Type: application/json' \
  -d '{"origin":{"latitude":52.5216,"longitude":13.4113},"destination":{"latitude":52.3667,"longitude":13.5033},"arrive_by":"2026-12-13T09:20:00+01:00"}'
```

Alle `/components/*` antworten mit `status`: `ok`, `no_results` (die Quelle hat geantwortet, aber nichts gefunden) oder `unavailable` (die Quelle hat nicht geantwortet, mit `error.code`). Ein Ausfall wird nie zu „nichts gefunden“ und nie stillschweigend zu einer Schätzung. Ungültige Eingaben sind `400` im einheitlichen Fehlerformat.

| Endpunkt | Eingabe | Antwort |
| --- | --- | --- |
| `GET /components` | – | Komponenten mit ihrer konfigurierten Quelle |
| `POST /components/geocoding` | `query`, `near` | `results[]` mit `label`, `latitude`, `longitude`, `source` |
| `POST /components/transit` | `origin`, `destination`, genau eins von `arrive_by` / `depart_after` | `connections[]` (Routen wie in `/local-route`), `walk`; bei `LOCAL_ROUTES=estimate` `unavailable` mit `not_configured` |
| `POST /components/taxi` | wie Transit | `estimate` mit `route`, `price`, `distance_km`, `duration_minutes`, immer `is_estimate: true` und `method` |
| `POST /components/places` | `kind`, `center`, `limit`, `radius_km`, `category`, `cuisine`, `min_stars`, `offset`, `exclude_ids` | `places[]`, `total`, `has_more`, `radius_km`, `source` |
| `POST /components/flights` | `origin`, `destination`, `departure.earliest/latest`, `travelers` | `flights[]` einer Richtung, `sources`, `demo_data` |

Für den agentischen Modus ([AGENTIC_MODE.md](AGENTIC_MODE.md)) rechnet `POST /trip` (`planner/trip.py`) eine Flugoption von Tür zu Tür: Eingabe `journey` (eine Option von `/plan`), `travelers`, optional `home`, `stay`, `stay_price`, `budget`, `ways` (Modus je Weg); Antwort `parts` in der Reihenfolge Weg zum Flughafen, Hinflug, Weg zur Unterkunft, Unterkunft, Rückweg, Rückflug, Weg nach Hause, dazu `missing`, `costs`, `budget` (`within`, `over`, `unknown`) und `flags` (geschätzt, Demo-Daten, ohne Preis). Puffer wie im geführten Chat: 120 min vor Abflug am Flughafen, 30 min nach der Landung.

## Entscheidungen

**Prozessgrenzen.** Die Komponenten sind Python-Pakete im Container des Journey Planners, keine eigenen Services. Gründe: Shared DEV deployt nur Backend und Planner (`deploy/cloud-run-dev.sh`); Geocoding, Fahrplan und Taxi haben keinen Zustand und keine eigenen Abhängigkeiten; ein weiterer Container brächte nur Netzwerk-Hops und Deployment-Aufwand. Die Grenze ist die Paket-Schnittstelle (`components/*/types.py`) – wer eine Komponente später herauslösen will, setzt dieselbe Schnittstelle als HTTP-Client um, wie es `components/places/client.py` für den Places Service schon tut. Flight Service und Places Service bleiben eigene Services wie bisher.

**Fahrplan: Transitous statt Google-Transit-Service.** Im Repo gibt es `domain-services/services/google-transit` (DS1-Vertrag v1.1). Für die Wege vor Ort passt er nicht: Der Vertrag kennt nur `departure_after`/`departure_before`, kein „ankommen bis“ – der Weg zum Flughafen muss aber zu einer Ankunftszeit passen. Das Verkehrsmittel vergröbert er auf `train`/`bus`/`ferry` (Tram, U-Bahn, S-Bahn und Regionalzug sind nicht mehr zu unterscheiden), einen reinen Fußweg liefert er nicht, und ohne `GOOGLE_MAPS_API_KEY` startet er nicht. Die Transit-Komponente bleibt deshalb bei Transitous; `TransitSource` in `components/transit/types.py` ist die Stelle, an der ein zweiter Fahrplan angeschlossen würde.

**Taxi ist eine Schätzung.** `FormulaTaxi` rechnet wie vorher: Luftlinie × 1,3; 4,30 € + 2,40 €/km; 45 km/h + 6 min, auf 5 Minuten aufgerundet. Jede Antwort trägt `is_estimate: true`, `source: "estimate"` und den Text der Formel in `method`.

**Flüge: Auswahl und Fallback unverändert.** `FLIGHT_PROVIDER` bedeutet dasselbe wie vorher: `dummy` (Demo-Flüge), `flight-service` (nur der Service; ein Ausfall ist ein Ausfall) und `auto` (der Service, bei einem Ausfall die Demo-Flüge mit einer Warnung im Log). Demo-Flüge erkennt man an `provider: "dummy"` im Angebot, `is_demo()` prüft das auch für Paare.

**Alte Importpfade bleiben.** `planner/providers/*.py` sind dünne Adapter mit den bisherigen Klassennamen und Signaturen (`geocode(query, near) -> [dict]`, `search(kind, center, ...) -> [dict]`, `EstimateRoutes`, `TransitousRoutes`, `ProviderError`, `TransportProvider`). Die alten Endpunkte antworten im selben Format; ihre Tests laufen bis auf die Logger-Namen unten unverändert.

## Was sich an den bestehenden Tests geändert hat

Kein Verhalten. Sechs `assertLogs`-Aufrufe nennen den Logger des Moduls, aus dem die Meldung kommt; die Meldungen stehen jetzt in den Komponenten:

| Test | vorher | jetzt |
| --- | --- | --- |
| `planner/test_places.py` (2×) | `planner.providers.place_search` | `components.places.client` |
| `planner/test_flight_service.py` (1×) | `planner.providers.flight_service` | `components.flights.service_client` |
| `planner/test_local.py` (3×) | `planner.providers.local_routes` | `planner.local_ways` |

Neu sind die Komponententests (`components/*/test_*.py`) und `planner/test_components_http.py`. `python manage.py test` findet beide.
