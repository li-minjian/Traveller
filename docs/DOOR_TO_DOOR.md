# Reise von Tür zu Tür

> **Stand:** Versuch auf dem Testbranch `feature/experiment-flight-map`. Der Code läuft und ist getestet, ist aber noch nicht für `main` gedacht. Er wird später je Ticket in sauberen Branches nachgebaut, siehe [Zuordnung zu den Tickets](#zuordnung-zu-den-tickets).

Bisher sucht Traveller Flüge zwischen zwei Städten. Dieser Stand führt die Reise weiter: von der Adresse des Users bis zur Unterkunft am Ziel. Der Main-Agent fragt Stück für Stück, das Backend speichert die Reise, und das Frontend zeigt sie als Schrittliste und auf der Karte.

Wie es danach weitergeht, steht in [DAY_PLAN.md](DAY_PLAN.md): die Tage am Ziel mit Terminen, Sehenswürdigkeiten und Restaurants.

Wer im Gespräch die nächste Frage stellt, wie die Wege als Fragen zum Anklicken kommen und wann zu Fuß statt Taxi geplant wird, steht in [CONVERSATION.md](CONVERSATION.md).

**Was geht:** Flug wählen, Startadresse nennen, Unterkunft nennen oder aus einer Liste wählen. Daraus entstehen der Weg zum Flughafen und der Weg vom Flughafen zur Unterkunft, und bei Hin- und Rückflug dieselben Wege zurück.
**Was noch nicht geht:** Bahn als Hauptstrecke, Preise für Bus und Bahn vor Ort.

## Rückreise

Bei einer Reise mit Rückflug entstehen aus denselben zwei Adressen vier Wege:

| Weg (`kind`) | von → nach | hängt am | Zeitpunkt |
| --- | --- | --- | --- |
| `access` | Zuhause → Abflughafen | Hinflug | Ankunft 2 Stunden vor Abflug |
| `egress` | Zielflughafen → Unterkunft | Hinflug | Abfahrt 30 Minuten nach der Landung |
| `return_access` | Unterkunft → Zielflughafen | Rückflug | Ankunft 2 Stunden vor Abflug |
| `return_egress` | Heimatflughafen → Zuhause | Rückflug | Abfahrt 30 Minuten nach der Landung |

- **Die Startadresse** ergibt `access` und `return_egress`, **die Unterkunft** `egress` und `return_access`. Der Agent fragt nichts zusätzlich.
- Jeder Weg hat sein eigenes Verkehrsmittel und seine eigene Auswahl. „Taxi für den Rückweg zum Flughafen“ ändert nur diesen Weg; ohne das Wort „Rückweg“ ist der Hinweg gemeint.
- Die ehrliche Taxi-Empfehlung gilt je Weg. Ein Rückflug um 07:25 Uhr heißt Abfahrt gegen 04:30 Uhr; dann rät der Agent zum Taxi.
- Ein eigenes Auto gibt es nur zu Hause: für `access` und `return_egress`.
- Wechselt der User von Hin- und Rückflug auf nur Hinflug, entfallen die beiden Rückwege.
- In der Datenbank hängt jeder Weg an seinem Flug (`Route.depends_on`). Ändert sich der Flug, werden seine Wege neu geplant.

Felder im Prompt: `return_access_mode`, `return_access_option`, `return_egress_mode`, `return_egress_option`. Code: `WAYS` in [`backend/planning/itinerary.py`](../backend/planning/itinerary.py), Tests in `backend/agent/test_return_ways.py`.

## Unterkunft aus einer Liste

Hat der User noch keine Unterkunft, schreibt er „Unterkunft suchen“. Der Agent zeigt Hotels aus dem Places Service, der User wählt eines, und es wird mit seinen Koordinaten zur Unterkunft der Reise. Alles dazu steht in [DAY_PLAN.md](DAY_PLAN.md#unterkunft-suchen).

## Ablauf

| Schritt | User | Was passiert | Liste und Karte |
| --- | --- | --- | --- |
| 1 | „Am 13.12. von Berlin nach Lissabon, nur Hinflug“ | Der Planner sucht Flüge. Der Agent listet sie und fragt, welche Verbindung es sein soll. | Vorschau der ersten Verbindung |
| 2 | „Ich nehme die erste“ oder Klick auf **Choose this connection** | Das Backend speichert den Flug. Der Agent nennt, wann man am Flughafen sein muss, und fragt: „Von wo startest du?“ | Flug und „am Flughafen sein“ |
| 3 | „Ich wohne am Alexanderplatz 1“ | Adresse → Koordinaten. Der Agent listet bis zu drei Wege mit Bahn und Bus und ein Taxi, so dass man zwei Stunden vor Abflug am Flughafen ist. Der beste Weg mit Bahn und Bus ist eingeplant. Der Agent fragt nach der Unterkunft. | davor: Fußweg, Bahn, Fußweg |
| 4 | „Mein Hotel ist in der Rua Augusta 100“ | Adresse → Koordinaten. Der Weg vom Flughafen startet frühestens 30 Minuten nach der Landung. | danach: Weg zur Unterkunft |

Danach kann der User jederzeit etwas ändern: einen anderen Flug anklicken, eine andere Adresse nennen, „Variante 2“ wählen oder „lieber mit dem Taxi zum Flughafen“ sagen. Die betroffenen Wege werden neu geplant.

So sieht die Liste der Wege im Chat aus (echte Daten, Flug um 06:10 Uhr):

```text
Zum Flughafen gibt es diese Möglichkeiten:
   1. 02:59–04:09 Uhr · 1 h 10 min · ohne Umstieg · 30 min zu Fuß · S9
   2. 02:46–04:06 Uhr · 1 h 20 min · 2 Umstiege · 17 min zu Fuß · N40, N6, N7X
   3. 02:48–04:06 Uhr · 1 h 18 min · 3 Umstiege · 9 min zu Fuß · M2, N40, N6, N7X
   Taxi: 03:25–04:10 Uhr · 45 min · etwa 67,00 € insgesamt (geschätzt)
Ehrlich gesagt würde ich hier ein Taxi nehmen: die Fahrt liegt mitten in der Nacht, 30 min Fußweg.
Eingeplant ist Möglichkeit 1. Sag „Taxi“ oder zum Beispiel „Variante 2“, wenn du es anders möchtest.
```

## Wer macht was

```
Frontend ──► Backend (Main-Agent) ──► Journey Planner ──► Flight Service   (Flüge)
   ▲              │      │                    ├──────────► Photon           (Adresse → Koordinaten)
   │              │      └──► LLM             └──────────► Transitous       (Bus und Bahn vor Ort)
   └── Reiseplan ─┘  (liest Nachrichten, formuliert)
```

- **Der Code entscheidet**, welcher Schritt dran ist, und plant die Wege.
- **Das LLM liest** nur, was der User sagt (Auswahl, Adresse, Verkehrsmittel), und schreibt einen Satz drumherum.
- **Zeiten, Preise und Adressen** in der Antwort hängt der Code an. Sie laufen nie durch das LLM.
- **Der Planner wird Stück für Stück aufgerufen:** einmal für die Flugsuche, dann je Adresse einmal `/geocode` und je Weg einmal `/local-route`. Wege werden nur für die gewählte Verbindung geplant, nicht für alle fünf Vorschläge.

## Datenmodell

Drei Tabellen im Backend ([`backend/planning/models.py`](../backend/planning/models.py), Migration `0005_door_to_door`):

```
PlanningSession ─┬─ Place   (Ort)        home, accommodation
                 └─ Route   (Weg)        access → main → egress, return
                       └─ Leg (Abschnitt) ein Flug, eine Bahnfahrt, ein Fußweg
```

**Ort (`Place`)** – ein genauer Ort, den der User genannt hat.

| Feld | Inhalt |
| --- | --- |
| `role` | `home` (Start) oder `accommodation` (Unterkunft); je Sitzung höchstens einer |
| `address` | was der User geschrieben hat |
| `label` | was die Adresssuche daraus gemacht hat, z. B. „Rua Augusta 100, 1100-050 Lissabon, Portugal“ |
| `latitude`, `longitude` | Koordinaten |
| `data_source` | `photon` oder `dummy` |

Flughäfen sind keine eigenen Orte. Sie stehen als Start und Ziel in den Abschnitten des Flugs.

**Weg (`Route`)** – ein zusammenhängender Teil der Reise.

| Feld | Inhalt |
| --- | --- |
| `kind` | `access` (Start → Flughafen), `main` (der gewählte Flug), `egress` (Flughafen → Unterkunft), `return` (Rückflug) |
| `state` | `chosen` oder `stale` (gehört zu einem früheren Flug und wird neu geplant) |
| `depends_on` | bei `access` und `egress` der Flug, an dessen Zeiten der Weg hängt |
| `mode` | `flight`, `transit`, `taxi` oder `car` |
| `journey_id` | ID der Verbindung aus dem Suchergebnis (nur Flug) |
| `is_estimate` | `true`, wenn die Zeiten aus der Entfernung geschätzt sind und nicht aus einem Fahrplan stammen |
| `data_source` | wer den Weg geliefert hat: `travelpayouts`, `dummy`, `transitous`, `estimate` |
| `price_amount`, `price_currency`, `price_basis` | Preis, falls bekannt |
| `price_source` | `service` (Preis aus der Datenquelle) oder `estimate` (Schätzung) |
| `booking_url` | Link zur Buchung (nur Flug) |

**Abschnitt (`Leg`)** – ein Stück ohne Umstieg.

| Feld | Inhalt |
| --- | --- |
| `position` | Reihenfolge im Weg |
| `mode` | `flight`, `walk`, `transit`, `taxi`, `car` |
| `vehicle` | bei Bus und Bahn die Art: `subway`, `bus`, `regional_rail` … |
| `origin_*`, `destination_*` | Name, Flughafencode (nur Flug) und Koordinaten von Start und Ziel |
| `departure_at`, `arrival_at` | Zeitpunkte, in der Datenbank in UTC |
| `departure_offset`, `arrival_offset` | Abstand der Ortszeit zu UTC in Minuten. Damit kommt die Zeit so wieder heraus, wie die Datenquelle sie geliefert hat (Lissabon ist eine Stunde hinter Berlin). |
| `operator`, `number` | Betreiber, Flugnummer oder Linie |
| `distance_km` | Entfernung, falls bekannt |
| `geometry` | Punkte `[[Breite, Länge], …]` der Linie für die Karte; bei Flügen leer |

Das gewünschte Verkehrsmittel steht an der Sitzung: `access_mode` und `egress_mode` (`transit`, `taxi`, `car`; zur Unterkunft kein `car`). Dort liegen auch die Wege, zwischen denen der User wählen kann (`way_options`, Migration `0006_way_options`). So wechselt „Variante 2“ oder „Taxi“ den Weg, ohne den Planner noch einmal zu fragen.

Der Agent arbeitet nicht direkt auf den Tabellen. Er bekommt die Reise als Objekt `Itinerary` im Speicher ([`backend/planning/itinerary.py`](../backend/planning/itinerary.py)), ändert es, und der Aufrufer speichert es am Ende. Das ist dasselbe Muster wie beim Reise-State. Schlägt ein Gesprächsschritt fehl, wird nichts gespeichert.

## Wie die Angaben erfragt werden

Das LLM gibt beim Lesen einer Nachricht sieben zusätzliche Felder zurück (`EXTRACTION_SCHEMA` in [`backend/agent/prompts.py`](../backend/agent/prompts.py)):

| Feld | Bedeutung | Beispiel |
| --- | --- | --- |
| `selected_option` | Nummer der Verbindung in der letzten Liste | „die erste“ → `1` |
| `home_address` | Adresse, Haltestelle oder Stadtteil, von dem der User startet | „Florastraße 10, Pankow“ |
| `accommodation_address` | Adresse oder Name der Unterkunft | „Rua Augusta 100“ |
| `access_mode` | wie der User zum Flughafen kommt | „mit dem Taxi“ → `taxi` |
| `egress_mode` | wie der User vom Flughafen zur Unterkunft kommt | `transit` oder `taxi` |
| `access_option`, `egress_option` | Nummer eines der gelisteten Wege mit Bahn und Bus | „Variante 2“ → `2` |

Diese Felder gehören **nicht** zum Reise-State. Der Reise-State hat weiter seine acht Felder, und eine Adresse löst keine neue Flugsuche aus.

Was als Nächstes gefragt wird, bestimmt `pending()` in [`backend/agent/door_to_door.py`](../backend/agent/door_to_door.py):

1. kein Flug gewählt, aber eine Ergebnisliste da → Auswahl
2. Flug gewählt, kein Start → Startadresse
3. Start da, keine Unterkunft → Unterkunft
4. sonst nichts mehr

Die offene Frage steht im Prompt als `Asked field`. So wird eine kurze Antwort wie „2“ oder „Florastraße 10“ richtig zugeordnet. Der Offline-Ersatz ([`backend/llm/offline.py`](../backend/llm/offline.py)) erkennt dieselben Angaben über feste Muster, damit alles ohne echtes LLM testbar ist.

## Regeln

| Regel | Wert | Wo |
| --- | --- | --- |
| Am Flughafen sein | 120 Minuten vor Abflug | `AIRPORT_BUFFER_MINUTES` in `planning/itinerary.py` |
| Flughafen verlassen | frühestens 30 Minuten nach der Landung | `ARRIVAL_BUFFER_MINUTES` |
| Nur Nahverkehr | Für die Wege vor Ort fragt der Planner nur Tram, U-Bahn, S-Bahn, Bus, Regionalzug und Fähre ab. Fernbusse und Fernzüge brauchen ein eigenes Ticket und haben hier keine Preise. | `LOCAL_MODES` in `components/transit/transitous.py` |
| Welcher Weg vorn steht | Es zählt die Zeit vom Losgehen bis zum Termin am Flughafen (oder von der Landung bis zur Ankunft). Ein Umstieg zählt wie 10 Minuten, Fußweg zählt doppelt. Die späteste Abfahrt allein ist kein Ziel. | `_ranked` in `planner/local_ways.py` |
| Taxi steht immer dabei | Der Planner liefert zu jedem Weg auch eine Taxi-Schätzung. Eingeplant wird trotzdem Bahn und Bus, bis der User etwas anderes sagt. | `options()` |
| Ehrliche Empfehlung | Liegt die Fahrt vor 5 Uhr, hat sie 3 oder mehr Umstiege, 25 Minuten Fußweg oder dauert sie 90 Minuten, sagt der Agent, dass er ein Taxi nehmen würde, und nennt den Grund. | `taxi_advice` in `agent/texts.py` |
| Taxi-Infos | Wählt der User ein Taxi, nennt der Agent, wie man eines bekommt. Die Angaben sind von Hand geprüft und kommen nicht vom LLM. Bisher gibt es nur Berlin; sonst kommt ein allgemeiner Hinweis. Gebucht wird hier nichts. | `agent/local_info.py` |
| Flughafen heißt Terminal | Für vier Flughäfen (BER, MUC, FRA, LIS) führt der Weg zum Bahnhof am Terminal statt zur Mitte des Flugfelds. | `TERMINALS` in `components/cities/airports.py` |
| Adresse zu weit weg | Liegt die gefundene Adresse mehr als 150 km vom Flughafen entfernt, wird sie nicht übernommen und der Agent fragt noch einmal. Das fängt falsche Treffer der Adresssuche ab. | `MAX_KM_TO_AIRPORT` in `agent/door_to_door.py` |
| Anderer Flug | Die Wege zum und vom Flughafen werden `stale` und im selben Schritt neu geplant. Die Adressen bleiben. | `Itinerary.choose_main` |
| Neue Suche | Ändert der User Datum, Personen, Budget oder Umstiege, sucht der Agent neu. Die alte Wahl gilt nicht mehr, die Adressen bleiben. | `Itinerary.clear_routes` |
| Andere Stadt | Ändert sich der Start- oder Zielort, wird die Adresse dort verworfen. | `handle_message` in `agent/main_agent.py` |
| Kein Fahrplan gefunden | Der Weg wird aus der Entfernung geschätzt und als Schätzung gekennzeichnet (`is_estimate`). Die Karte zeigt dann eine gerade, gepunktete Linie. | `TransitousRoutes` im Planner |
| Weg nicht planbar | Ist der Planner gerade nicht erreichbar, sagt der Agent das. Mit der nächsten Nachricht wird es erneut versucht. | `door_to_door._plan` |
| Summe | Flugpreis mal Personen plus Taxi. Wege ohne Preis stehen in `unpriced`, damit niemand die Summe für die Gesamtkosten hält. | `total_price` in `planning/itinerary.py` |

## Schnittstellen

### Backend

**`GET /api/v1/planning-sessions/{id}/itinerary/`** liefert die gespeicherte Reise. Gekürztes Beispiel:

```json
{
  "status": "planned",
  "title": "Berlin Brandenburg Airport → Lisbon Humberto Delgado Airport",
  "places": {
    "home": {"role": "home", "address": "Alexanderplatz 1, Berlin",
             "label": "Alexanderplatz, Dircksenstraße 2, 10179 Berlin, Deutschland",
             "latitude": 52.521566, "longitude": 13.41128, "source": "photon"},
    "accommodation": null
  },
  "modes": {"access": "transit", "egress": "transit"},
  "routes": [
    {"kind": "access", "state": "chosen", "mode": "transit", "journey_id": null,
     "is_estimate": false, "source": "transitous", "price": null, "is_price_estimate": false,
     "booking_url": null,
     "departure": "2026-12-13T08:31:00+01:00", "arrival": "2026-12-13T09:13:00+01:00",
     "duration_minutes": 42,
     "legs": [
       {"mode": "transit", "vehicle": "regional_rail",
        "origin": {"name": "S+U Alexanderplatz Bhf (Berlin)", "code": null, "latitude": 52.5215, "longitude": 13.4112},
        "destination": {"name": "S Ostkreuz Bhf (Berlin)", "code": null, "latitude": 52.5031, "longitude": 13.469},
        "departure": "2026-12-13T08:33:00+01:00", "arrival": "2026-12-13T08:41:00+01:00",
        "operator": "DB Regio AG", "number": "RE2", "distance_km": 4.6,
        "geometry": [[52.5215, 13.4112], [52.5031, 13.469]]}
     ]},
    {"kind": "main", "state": "chosen", "mode": "flight", "journey_id": "…",
     "source": "travelpayouts", "price": {"amount": 85.0, "currency": "EUR", "basis": "per_person"},
     "is_price_estimate": true, "booking_url": "https://…", "legs": ["…"]}
  ],
  "airport_buffer_minutes": 120,
  "total_price": {"amount": 85.0, "currency": "EUR", "basis": "trip_total",
                  "is_estimate": true, "unpriced": ["access"]}
}
```

- `status` ist `empty`, bis eine Verbindung gewählt ist; `routes` ist dann leer.
- Jeder Weg hat außerdem `transfers` (Umstiege) und `walk_minutes` (Minuten zu Fuß).
- `options` hat die Form `{"access": [Weg, …], "egress": [Weg, …]}`: die Wege zur Auswahl, Bahn und Bus zuerst, dann das Taxi.
- Ein Weg mit `mode` `taxi` hat `contacts`: `[{"name", "phone", "url", "kind"}]`. `kind` ist `local` (Taxizentrale der Stadt) oder `app` (Apps, die es in vielen Städten gibt).
- `routes` steht in Reihenfolge der Reise: `access`, `main`, `egress`, `return`.
- Alle Zeiten sind Ortszeit mit UTC-Abstand, genau wie im Suchergebnis.
- Den Schritt „am Flughafen sein“ gibt es nicht als Abschnitt. Das Frontend bildet ihn aus `airport_buffer_minutes` und der Abflugzeit.
- Eine Sitzung, die es nicht gibt oder die einem anderen Browser gehört, ergibt `404`.

**Auswahl per Klick:** `POST /api/v1/planning-sessions/{id}/messages/` mit `{"fields": {"selected_journey": "<ID der Verbindung>"}}`. Die ID muss aus dem letzten Suchergebnis der Sitzung stammen, sonst `400`. Die Antwort hat dieselbe Form wie jeder Gesprächsschritt; der Agent antwortet mit der nächsten Frage. Die Auswahl im Chat („ich nehme die zweite“) braucht keinen neuen Parameter.

Nach einer Suche hängt der Agent an die Liste der Verbindungen die Frage, welche es sein soll.

### Journey Planner

Beide Endpunkte sind intern, wie `POST /plan`. Nur das Backend ruft sie auf.

**`POST /geocode`** – Adresse zu Koordinaten.

```json
{"query": "Alexanderplatz 1", "near": "Berlin"}
```
```json
{"status": "ok", "error": null, "results": [
  {"label": "Alexanderplatz, Dircksenstraße 2, 10179 Berlin, Deutschland",
   "latitude": 52.521566, "longitude": 13.41128, "source": "photon"}]}
```

`near` ist die Stadt der Reise; Treffer in ihrer Nähe kommen zuerst. `status` ist `ok`, `no_results` oder `error` (Quelle nicht erreichbar).

**`POST /local-route`** – ein Weg zwischen zwei Punkten, gebunden an eine Zeit.

```json
{"origin": {"latitude": 52.5216, "longitude": 13.4113, "label": "Alexanderplatz 1"},
 "destination": {"latitude": 52.3667, "longitude": 13.5033, "label": "Flughafen BER"},
 "arrive_by": "2026-12-13T09:20:00+01:00", "mode": "transit"}
```

Genau eine der beiden Zeiten muss gesetzt sein: `arrive_by` (spätestens dann da sein, für den Weg zum Flughafen) oder `depart_after` (frühestens dann los, für den Weg vom Flughafen). `mode` ist `transit`, `taxi` oder `car`. Ein Punkt darf `code` tragen, den IATA-Code eines Flughafens; dann führt der Weg zu dessen Terminal. Die Antwort enthält `route` (der beste Weg für `mode`) mit `legs`, `departure`, `arrival`, `duration_minutes`, `transfers`, `walk_minutes`, `is_estimate` und `source`, dazu `options`: bis zu drei Wege mit Bahn und Bus, der beste zuerst, und ein Taxi.

## Datenquellen

| Aufgabe | Quelle | Konto nötig | Einstellung im Planner |
| --- | --- | --- | --- |
| Flüge | Flight Service (Travelpayouts) | Token von Travelpayouts | `FLIGHT_PROVIDER` |
| Adresse → Koordinaten | [Photon](https://photon.komoot.io) (OpenStreetMap) | nein | `GEOCODER=photon` oder `dummy` |
| Bus und Bahn vor Ort | [Transitous](https://transitous.org) (offene Fahrplandaten) | nein | `LOCAL_ROUTES=transitous` oder `estimate` |
| Taxi, Auto | Schätzung aus der Entfernung | nein | immer |
| Karte | OpenStreetMap-Kacheln über Leaflet | nein | – |

- `docker compose up` nutzt Photon und Transitous. Tests und der CI-Stack (`ci/compose.yaml`) nutzen `dummy` und `estimate`: kein Netz, immer dieselbe Antwort.
- **Kein Google.** Google Maps braucht ein Abrechnungskonto mit Zahlungsmittel und erlaubt das Speichern der Ergebnisse nur eingeschränkt.
- **Fair bleiben:** Photon und Transitous sind kostenlose Dienste von Freiwilligen. Der Planner schickt den Namen der Anwendung als `User-Agent` mit (`HTTP_USER_AGENT`). Für mehr als ein Studienprojekt mit wenigen Anfragen sind sie nicht gedacht.
- **Keine Preise für Bus und Bahn:** Transitous liefert Zeiten und Linien, aber keine Tarife. Der Taxipreis ist eine grobe Rechnung (Grundpreis plus Preis je Kilometer) und immer als Schätzung markiert.
- **Flughafen-Koordinaten** sind die Mitte des Flugfelds. Für BER, MUC, FRA und LIS kennt der Planner den Bahnhof am Terminal. Bei allen anderen ist der Fußweg zur Haltestelle nur ungefähr. Damit trotzdem eine Verbindung gefunden wird, erlaubt der Planner bis zu 30 Minuten Fußweg am Anfang und am Ende.

## Oberfläche

- **Links der Chat.** Ein neuer Chat ist leer bis auf eine Begrüßung: keine Beispielreise, keine Flächen mit vorgefertigten Antworten.
- **Antworten sind gegliedert.** Der Agent schickt weiter reinen Text. Das Frontend erkennt darin die festen Zeilen des Backends und stellt sie als Bausteine dar: Liste der Wege oder Verbindungen, Fakten wie „Start: …", Hinweis („Ehrlich gesagt …") und die Frage am Ende. Was auf kein Muster passt, bleibt normaler Text; es geht nichts verloren (`messageBlocks.ts`, `MessageBody.tsx`). Bei einer Suche stehen die Flugkarten an der Stelle der Liste und tragen deren Nummern.
- **Die drei Bereiche sind verstellbar.** Die Trennlinien lassen sich ziehen (oder mit den Pfeiltasten bewegen), ein Doppelklick stellt die Standardbreite wieder her. Die Breiten merkt sich der Browser (`useColumns.tsx`).
- **In der Mitte der Plan.** Oben stehen die Tage nebeneinander, jeder mit seinen Kosten. Tage zwischen An- und Abreise sind gesperrt (Schloss), weil es dafür noch nichts zu planen gibt. Darunter zeigt der gewählte Tag seine Abschnitte nummeriert an einem Zeitstrahl: Weg zum Flughafen, Flug, Weg zur Unterkunft, Unterkunft. Jeder Abschnitt listet seine einzelnen Stücke.
- **Rechts die Karte des gewählten Tages**, darunter die Kosten: Flüge, Wege, Summe für alle Reisenden, und der Anteil am Budget, falls eines genannt ist.
- Ein Klick auf einen Abschnitt oder ein einzelnes Stück zoomt die Karte dorthin; ein zweiter Klick zeigt wieder den ganzen Tag.
- Farben: Wege am Boden gelb, Flüge blau, Unterkunft grün, in Liste und Karte gleich.
- Die frühere Beispielreise nach Barcelona wird nicht mehr angezeigt. Ihre Dateien (`ItineraryPanel.tsx`, `MapPanel.tsx`, `itinerary.ts`) liegen noch im Ordner, werden aber nicht mehr benutzt.

## Ausprobieren

```sh
docker compose up --build --wait
docker compose exec -T backend python manage.py migrate
```

Dann <http://localhost:3000/chat> öffnen und das Gespräch aus der Tabelle oben führen.

Ohne Browser führt ein Kommando dasselbe Gespräch und druckt Nachrichten, Aufträge an den Planner und die gespeicherte Reise:

```sh
docker compose exec -T backend python manage.py demo_outbound --date 2026-12-13
docker compose exec -T backend python manage.py demo_outbound --home "Florastraße 10, Berlin" --taxi
```

Tests:

```sh
docker compose exec -T backend python manage.py test agent.test_door_to_door --noinput
docker compose exec -T journey-planner python manage.py test planner.test_local --noinput
docker compose exec -T frontend npm test -- --run
```

Der Durchstich `ci/stack-smoke.py` führt den ganzen Ablauf im Offline-Stack durch alle Services.

## Wo was im Code steht

| Teil | Datei |
| --- | --- |
| Tabellen Ort, Weg, Abschnitt | `backend/planning/models.py`, `migrations/0005_door_to_door.py` |
| Reise laden, ändern, speichern, ausgeben | `backend/planning/itinerary.py` |
| Endpunkt `…/itinerary/`, Auswahl per Klick | `backend/planning/views.py`, `urls.py` |
| Nächster Schritt, Wege planen | `backend/agent/door_to_door.py` |
| Einbindung in den Gesprächsschritt | `backend/agent/main_agent.py` (Schritt 3) |
| Felder und Aufgaben für das LLM | `backend/agent/prompts.py` (Prompt-Version `v7`) |
| Taxi-Infos je Stadt | `backend/agent/local_info.py` |
| Deutsche Texte mit Zeiten und Preisen | `backend/agent/texts.py` |
| Muster des Offline-Ersatzes | `backend/llm/offline.py` |
| Aufrufe des Planners | `backend/agent/planner_client.py` (`geocode`, `local_routes`) |
| Beispielgespräch | `backend/planning/management/commands/demo_outbound.py` |
| Adresssuche | `journey-planner/components/geocoding/` |
| Wege vor Ort | `journey-planner/planner/local_ways.py` (Routenrechner), `components/transit/` (Fahrplan), `components/taxi/` (Schätzung) |
| Flüge aus dem Flight Service | `journey-planner/components/flights/service_client.py`, `components/cities/airports.py` |
| Endpunkte des Planners | `journey-planner/planner/views.py`, `contract.py`, `config/urls.py` |
| Tage, Abschnitte und Kosten aus der gespeicherten Reise | `frontend/src/features/chat/route.ts` (`routeFromItinerary`) |
| Tagesleiste und Zeitstrahl, Karte, Kosten | `frontend/src/features/chat/RoutePanel.tsx`, `RouteMap.tsx`, `CostPanel.tsx` |
| Laden und Auswahl im Chat | `frontend/src/features/Chat.tsx`, `frontend/src/api/client.ts` |
| Mock-Backend für Frontend-Tests | `frontend/src/mocks/handlers.ts`, `itinerary.ts` |

## Bekannte Grenzen

- Die Wege der Rückreise nutzen dieselben Adressen wie die Hinreise. Eine andere Adresse für die Rückkehr (zum Beispiel direkt zur Arbeit) geht noch nicht.
- Die Adresssuche nimmt den ersten Treffer. Der Agent nennt, was er gefunden hat, damit der User korrigieren kann. Eine Rückfrage bei mehreren Treffern gibt es noch nicht.
- Der Flight Service liefert nur Direktflüge und oft nur einen Flug je Tag und Strecke, mit Preisen aus einem Zwischenspeicher. Sie sind als Schätzpreis markiert.
- Nennt der User Adresse und geänderte Reisedaten in einer Nachricht, wird neu gesucht und die Adresse aus dieser Nachricht nicht übernommen. Er muss sie danach noch einmal nennen.
- Das Frontend baut die Schritttitel selbst auf Englisch; die Antworten des Agenten sind deutsch oder in der Sprache der Nachricht.

## Zuordnung zu den Tickets

Für die späteren sauberen Branches. Die Tickets sind auf Grundlage dieses Versuchs anzupassen.

| Ticket | Was davon hier steckt |
| --- | --- |
| DS13-1 #111 Geocoding | `components/geocoding/`, `POST /geocode` – im Versuch im Planner statt als eigener Service, und mit Photon statt Google |
| DS13-2 #112 Routen | Schätzung in `planner/local_ways.py` (`LocalRouter`), Taxi in `components/taxi/` |
| DS10-1 #113, DS10-2 #114 Wege vor Ort | `TransitousRoutes`, `POST /local-route` – ebenfalls im Planner statt als eigener Service |
| JP04-1 #115 Provider für den DS1-Vertrag | `components/flights/service_client.py`, `FLIGHT_PROVIDER`, Flughäfen mit Koordinaten in den Legs |
| JP06-1 #117 Hinreise von der Startadresse bis zur Unterkunft | Planung der Wege um den Flug: Puffer, `arrive_by`, `depart_after` (im Versuch im Backend, `agent/door_to_door.py`) |
| JP06-2 #118 Rückreise und Summen über die ganze Reise | `return_access` und `return_egress`, Summe über beide Flüge und alle Wege mit Preis |
| AG09-1 #119, AG09-2 #120 Startadresse und Unterkunft | neue Felder im Prompt, Lesen aus dem Chat, Fragen des Agenten – als eigene Tabellen statt im Reise-State |
| AG10-1 #121 Reiseplan-Modell und Endpoint | `Place`, `Route`, `Leg`, `GET …/itinerary/` |
| AG10-2 #122 Gewählte Reiseoption übernehmen | `selected_journey`, Auswahl im Chat, `Itinerary.choose_main` |
| IN04 #106 Durchstich | `flight-service` in `compose.yaml`, zweiter Test in `ci/stack-smoke.py`, `demo_outbound` |
| F11 #140, F12 #141 (Frontend) | `routeFromItinerary`, `RoutePanel`, `RouteMap`, `getItinerary` – berührt das Datenformat, das dort geklärt werden soll |

Offen und mit dem Team zu klären: Ob Adresssuche und Wege vor Ort im Planner bleiben oder eigene Services werden (DS10, DS13), und ob die Wegplanung um den Flug im Backend bleibt oder in den Planner wandert (JP06).
