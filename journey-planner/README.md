# Journey Planner

Eigener Service mit Django 5.2 LTS und Django REST Framework, Python 3.14, Port 8001. Er nimmt den Suchauftrag des Main-Agent entgegen, fragt seine Provider nach Verbindungen, filtert nach den harten Kriterien, sortiert und antwortet mit höchstens fünf Varianten. Nennt der Auftrag einen Zeitraum für den Rückflug, sucht er beide Richtungen und antwortet mit Paaren aus Hin- und Rückflug. Er hat **keine Datenbank und kein LLM**, dieselbe Anfrage ergibt immer dieselbe Antwort.

Bisher enthält dieser Ordner nur die Anbindung an die Transportservices: eine eigene Umsetzung des DS1-Vertrags als Python-Typen, den generischen Aufrufer und Mock-Services. Verbindlich ist der Vertrag in [`domain-services/contract/openapi.yaml`](../domain-services/contract/openapi.yaml); der Code hier ist nur die Sicht des Journey Planners darauf.

```python
from journey_planner import JourneySearchRequest, search_all
from journey_planner.mocks import mock_flight_service, mock_taxi_service, mock_train_service

request = JourneySearchRequest.from_dict({
    "origin_id": "berlin",
    "destination_id": "munich",
    "departure_after": "2026-12-15T06:00:00+01:00",
    "passengers": [{"age": 34}, {"age": 8}],
})
results = await search_all([mock_flight_service(), mock_train_service(), mock_taxi_service()], request)
for result in results:
    print(result.service_id, result.status, len(result.journeys))
```

Der Vertrag, alle Regeln und Status- und Fehlerfälle: **[domain-services/contract/README.md](../domain-services/contract/README.md)**.

## Aufbau

| Pfad | Inhalt |
| --- | --- |
| `journey_planner/contract.py` | DS1-Vertrag als Python-Typen (Request, `Journey`/`Leg`/`Offer`, Status, Fehler, `TransportService`-Protocol); prüft alle Regeln aus `openapi.yaml` und der Vertrags-README beim Anlegen |
| `journey_planner/http_binding.py` | HTTP-Statuscodes ↔ Ergebnis (`200`, `400`, `429`, `5xx`, keine Antwort) |
| `journey_planner/gateway.py` | generischer Aufrufer `search_one` / `search_all` mit Timeout, parallel über alle Services; macht aus Hängen, Exceptions und vertragswidrigen Antworten `unavailable` |
| `journey_planner/mocks.py` | Mock-Services `flight`, `train` und `taxi` |
| `tests/` | Tests für Typen, HTTP-Abbildung, Aufrufer und Mocks; prüfen auch die Beispiele aus `domain-services/contract/examples/` |

## Mocks

| Service | Anbieter | Strecken (täglich) | zeigt |
| --- | --- | --- | --- |
| `flight` | `mock-airline`, `mock-charter` | Berlin → München (3 Flüge), Berlin → Paris (direkt und über Frankfurt) | unbekannter Preis, ausverkaufter Tarif, Umstieg |
| `train` | `mock-rail` | Berlin → München (2 Züge), Berlin → Paris über Köln | `offers: null`, `offers: []`, Preisschätzung, Umstieg |
| `taxi` | `mock-taxi` (Festpreis-Schätzung), `mock-ride` (Preisspanne, wie Uber) | beliebige Punkte in Berlin, Potsdam, München, Köln, Frankfurt, Paris; bis 150 km | Koordinaten, `is_on_demand`, `price_upper`, Fahrzeugklassen nach Gruppengröße |

Altersabhängige Tarife: Bahn – unter 6 Jahren frei, unter 15 halber Preis; Flug – unter 2 Jahren 10 %, unter 12 Jahren 75 %. Ohne Alter gilt der Erwachsenentarif. Mit `unavailable_providers=[...]` und `delay_seconds=...` lassen sich Ausfälle (`partial`, `unavailable`) und Timeouts simulieren.

Nur Python-Standardbibliothek, Python ≥ 3.12 (Projektstandard 3.14).

Die DS1-Tests laufen mit `python manage.py test` zusammen mit den Planner-Tests, oder einzeln ohne Django:

```sh
cd journey-planner
python3 -m unittest tests.test_contract -v
```

Die Tests brauchen kein Netz und keine Zugangsdaten. Sind `jsonschema` und `pyyaml` installiert, prüft ein zusätzlicher Test die Beispiele gegen `openapi.yaml`; sonst wird er übersprungen. `domain-services/contract/examples/result-success.json` ist echte Ausgabe des Flug-Mocks: Ändert sich der Mock, schlägt `test_examples_match_mock_output` fehl.

### Worauf man achten muss

- **Timeout:** Das Backend wartet höchstens `JOURNEY_PLANNER_TIMEOUT_SECONDS` (Standard 10 Sekunden) auf den Planner. Die Provider werden nacheinander abgefragt, bei Hin- und Rückflug jeder zweimal. Die Summe ihrer Timeouts muss also auch dann darunter bleiben. Sonst meldet der Chat einen nicht erreichbaren Planner statt `provider_unavailable`.
- **Orte:** Der Auftrag enthält Ortsnamen so, wie der Agent sie aus dem Gespräch gelesen hat, etwa „Berlin“ oder „Lissabon“. Wer daraus die Orts-IDs von DS1 macht, ist offen, siehe [ARCHITECTURE_PROTOTYPE.md](../docs/ARCHITECTURE_PROTOTYPE.md#5-offene-punkte). Kennt der Provider einen Ort nicht, liefert er `[]`.
- **Budget und Umstiege** darf der Provider an den Service weitergeben, wenn DS1 das vorsieht, um weniger Daten zu holen. Verlassen darf er sich darauf nicht, und der Grund für „keine Treffer“ wird dann ungenauer. Bei Hin- und Rückflug gilt `max_price` für beide Flüge zusammen und nicht für den einzelnen Flug.
- **Weitere Verkehrsmittel:** Ein Provider mit anderem `mode` wird erst gefragt, wenn der Auftrag dieses Verkehrsmittel nennt. Dafür müssen `SUPPORTED_MODES` in `planner/contract.py`, `SEARCH_CONTRACT.md` und der Agent (`modes` in `backend/agent/main_agent.py`) erweitert werden. Das ist dann mehr als ein neuer Provider.

## Komponenten und Routenrechner

Geocoding, Fahrplan, Taxi-Schätzung, Orte und Flüge sind eigene Komponenten in `components/`, ohne Django aufrufbar und testbar (`python3 -m unittest discover -s components -t .`) und einzeln über `/components/*` erreichbar. Der Routenrechner in `planner/` kombiniert sie über die Schnittstellen in `planner/ports.py`. Was wo liegt, die Aufrufwege und die Entscheidungen: [docs/PLANNER_COMPONENTS.md](../docs/PLANNER_COMPONENTS.md).

## Adressen und Wege vor Ort (Versuch)

Auf dem Testbranch hat der Planner drei weitere interne Endpunkte: `POST /geocode` (Adresse zu Koordinaten, über Photon), `POST /local-route` (Weg zum oder vom Flughafen und Wege zwischen zwei Orten eines Tages, über Transitous oder als Schätzung; mit `mode: "auto"` entscheidet er zwischen zu Fuß und Nahverkehr) und `POST /place-search` (Sehenswürdigkeiten, Restaurants und Unterkünfte aus dem Places Service, siehe [docs/DAY_PLAN.md](../docs/DAY_PLAN.md)). Dazu fragt er Flüge über `FLIGHT_PROVIDER` beim Flight Service ab. Beschreibung, Beispiele und Einstellungen stehen in [docs/DOOR_TO_DOOR.md](../docs/DOOR_TO_DOOR.md).
