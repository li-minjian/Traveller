# Überblick: So arbeitet Traveller

Stand nach #188. Traveller plant Reisen im Chat, in zwei Modi. **Geführt** ist der Standard: Der Code führt das Gespräch Schritt für Schritt, das Sprachmodell liest und formuliert. **Agentisch** nimmt eine freie Anfrage entgegen, fragt Fehlendes gesammelt nach und plant dann selbstständig mit Spezialagenten und Werkzeugen. Beide Modi nutzen denselben Journey Planner und dieselben Datenquellen. Keiner bucht etwas.

Die Einzelheiten stehen in den verlinkten Dokumenten; diese Seite zeigt, wie die Teile zusammenhängen.

## Die Dienste

| Dienst | Aufgabe | Lokal |
| --- | --- | --- |
| `frontend` | React-Oberfläche: Chat mit Umschalter „Geführt / Agentisch“, Reiseformular, Statusseite | [localhost:3000](http://localhost:3000) |
| `backend` | Django-API. `planning/` und `agent/`: geführter Chat. `agentic/`: agentischer Modus. `llm/`: Sprachmodell des geführten Chats | [localhost:8000](http://localhost:8000/api/v1/health/) |
| `mcp-server` | Werkzeuge für die Sprachmodelle (MCP): `search_places`, `find_location`, `search_flights`, `transit_connections`, `taxi_estimate`, `plan_door_to_door` | localhost:8103 |
| `journey-planner` | Routenrechner und Komponenten: Flüge, Adresssuche, Fahrplan, Taxi, Orte, Reise von Tür zu Tür. Ohne Sprachmodell, ohne Datenbank | [localhost:8001](http://localhost:8001/components) |
| `flight-service` | Flüge von Travelpayouts im Vertrag der Domain Services | localhost:8101 |
| `places-service` | Hotels, Sehenswürdigkeiten, Restaurants aus OpenStreetMap, Wikidata und Wikipedia | localhost:8102 |
| `db` | PostgreSQL, nur für das Backend | – |

## Zwei Wege durch das System

```text
                 ┌─ Geführt ───▶ backend planning/ + agent/ ──── PlannerClient ────▶ journey-planner
                 │               (Code führt, LLM liest/schreibt)  │                  /plan, /local-route, …
 frontend ──────┤                                                  └─ MCP: 2 Tools ─┐
 (Umschalter)    │                                                                   ▼
                 └─ Agentisch ─▶ backend agentic/ ── Toolkit + Register ── MCP: 6 Tools ──▶ journey-planner
                                 (Orchestrator +                                             /plan, /geocode,
                                  Flug-/Orts-Spezialist)                                     /components/*, /trip
                                                                                    └──────▶ places-service

 journey-planner ──▶ Komponenten ──▶ Photon (Adressen), Transitous (Fahrplan), Taxi-Formel,
                                     flight-service ──▶ Travelpayouts, places-service ──▶ Photon, OSM, Wikipedia
```

Das Frontend spricht nur mit dem Backend. Der geführte Chat nutzt vom MCP-Server weiter nur seine zwei Tools; die vier neuen sind für den agentischen Modus.

## Geführter Modus

Ein Gesprächsschritt: Das Sprachmodell liest die Nachricht als strukturierte Daten, der Code prüft jeden Wert, entscheidet über Nachfragen, Bestätigen oder Suchen und ruft den Journey Planner. Die Liste der Verbindungen mit Preisen und Zeiten hängt immer der Code an. Ohne Zugangsdaten läuft der Chat mit einem regelbasierten Ersatz (`LLM_PROVIDER=offline`). Details: [ARCHITECTURE_PROTOTYPE.md](ARCHITECTURE_PROTOTYPE.md), [CONVERSATION.md](CONVERSATION.md), [DOOR_TO_DOOR.md](DOOR_TO_DOOR.md).

## Agentischer Modus

Eine Nachricht an `POST /api/v1/agent-conversations/{id}/messages/` ([API.md](API.md#post-apiv1agent-conversationsidmessages)) startet einen Zug im Hintergrund und bekommt sofort `202`. Die Oberfläche fragt den Zug jede Sekunde ab (`GET …/turns/{turn_id}/`) und zeigt seine Schritte, bis die Antwort da ist. Der Zug läuft so:

1. **Lease statt Sperre.** Der Zug reserviert die Unterhaltung mit einem kurzen `UPDATE`. Während Modell und Werkzeuge laufen, ist keine Transaktion und keine Zeilensperre offen. Eine zweite Nachricht derselben Unterhaltung bekommt solange `409`.
2. **Lesen.** Ein Modellaufruf trägt die Nachricht in den Brief der Unterhaltung ein: Art der Anfrage (Reise, Weg vor Ort, Orte), Reisedaten, Adressen, Wünsche.
3. **Rückfragen.** Fehlen Angaben, kommen alle Fragen auf einmal zurück. Die Antwort geht in dieselbe Unterhaltung, der Brief wächst weiter.
4. **Planen.** Der Orchestrator (LangChain `create_agent` auf Gemini) wählt die nötigen Schritte. Flüge und Orte geben Spezialagenten mit eigenen Tools und Aufrufgrenzen zurück. Adresssuche, Fahrplan, Taxi und die Reise von Tür zu Tür sind direkte Werkzeuge. Was unabhängig ist, läuft parallel.
5. **Nur geprüfte Daten.** Jedes Werkzeugergebnis kommt in ein Register; das Modell sieht nur ids. Den Vorschlag baut der Code aus dem Register. Schätzungen, Demo-Daten, Fehlendes, nicht Erreichbares und nicht Geplantes sind markiert, das Budget prüft der Routenrechner. Die Zusammenfassung des Modells ist reiner Text ohne Ziffern; enthält sie doch eine oder eine Budget-Aussage, die die Budgetprüfung nicht deckt, ersetzt der Code sie.
6. **Speichern.** Nachricht, Antwort und Brief kommen in einer kurzen Transaktion in die Datenbank, dann wird die Lease frei. Ein gescheiterter Zug speichert nichts.

Grenzen je Nachricht (einstellbar, siehe [DEVELOPMENT.md](DEVELOPMENT.md#umgebungsvariablen)): 90 s Zeitbudget, 30 s je Modellaufruf, 20 s je Tool, 10 Modell- und 16 Toolaufrufe, je Spezialist 4 und 3, höchstens 2 Züge gleichzeitig je Backend-Prozess (sonst `503 agent_busy`). Jeder Zug zählt seine Tokens. Ein Rate-Limit (429) oder Serverfehler (5xx) von Gemini wird höchstens zweimal wiederholt, solange das Zeitbudget reicht. Ein Werkzeug, das nicht antwortet, wird in derselben Nachricht nicht noch einmal gefragt; der Vorschlag zeigt, was trotzdem gefunden wurde.

Wer was entscheidet:

| Aufgabe | Wer |
| --- | --- |
| Anfrage verstehen, Rückfragen formulieren | Sprachmodell (Lesen), Code (welche Angaben fehlen) |
| Welche Werkzeuge, welcher Flug, welches Hotel | Orchestrator und Spezialagenten, als Wahl von ids |
| Preise, Zeiten, Wege, Summen, Budgetprüfung | Code und Journey Planner |
| Was als geschätzt, Demo oder fehlend gilt | Code |
| Kurze Zusammenfassung | Sprachmodell, vom Code geprüft |

Fällt der agentische Modus aus, zeigt die Oberfläche eine Meldung; der geführte Chat läuft unberührt weiter. Details: [AGENTIC_MODE.md](AGENTIC_MODE.md).

## Journey Planner: Komponenten und Routenrechner

Jede Fähigkeit ist eine eigene Komponente unter `journey-planner/components/` (geocoding, transit, taxi, places, flights, cities), ohne Django aufruf- und testbar und einzeln über `POST /components/<name>` erreichbar. Der Routenrechner kombiniert sie: `planner/service.py` für Flüge, `planner/local_ways.py` für Wege vor Ort, `planner/trip.py` für `POST /trip` (Wohnung → Flughafen → Flug → Unterkunft und zurück). Die alten Endpunkte (`/plan`, `/geocode`, `/local-route`, `/place-search`) antworten aus denselben Komponenten. Details: [PLANNER_COMPONENTS.md](PLANNER_COMPONENTS.md).

## Datenquellen: live oder Demo

| Daten | Quelle | Einstellung | Ohne die Quelle |
| --- | --- | --- | --- |
| Sprachmodell | Gemini | `LLM_PROVIDER=gemini`, `LLM_API_KEY` | geführt: regelbasierter Ersatz; agentisch: `503`, nur der geführte Modus |
| Flüge | Travelpayouts über den Flight Service | `TRAVELPAYOUTS_API_TOKEN`, `FLIGHT_PROVIDER=auto` | erfundene Demo-Flüge, als Demo markiert |
| Adressen | Photon | `GEOCODER=photon` | `GEOCODER=dummy`: feste Ersatzpunkte, als Demo markiert |
| Fahrplan | Transitous | `LOCAL_ROUTES=transitous` | aus der Entfernung geschätzt, als Schätzung markiert |
| Taxi | eigene Formel | – | immer eine Schätzung |
| Hotels, Orte | Places Service: Photon, OpenStreetMap, Wikidata, Wikipedia | `PLACES_SOURCE=live` | `PLACES_SOURCE=sample`: erfundene Orte |
| Hotelpreise | keine Quelle | – | Preis unbekannt; das Budget bleibt bei Reisen mit Unterkunft „noch nicht sicher“ |

Travelpayouts liefert zwischengespeicherte Preise, keine Live-Angebote; der Vorschlag markiert solche Flüge deshalb als geschätzt. Transitous hat Fahrpläne nur für die kommenden Wochen. Am 8.12.2026 antwortete die Such-API von Photon aus unserem Netz nicht (Verbindung ja, Antwort nein); damit fallen Adresssuche und Live-Ortssuche aus.

## Ausprobieren

```sh
cp .env.example .env            # LLM_PROVIDER=gemini und LLM_API_KEY eintragen, für Flüge TRAVELPAYOUTS_API_TOKEN
docker compose up --build -d
```

Dann [localhost:3000/chat](http://localhost:3000/chat) öffnen und oben auf „Agentisch“ umschalten. Gute erste Anfragen:

- Reise: „Wir möchten vom 17. bis 21. Dezember 2026 zu zweit von Berlin nach Lissabon fliegen, Budget 1500 Euro insgesamt. Bitte ein Hotel mit mindestens 3 Sternen in der Nähe der Rua Augusta. Wir wohnen in der Florastraße 10, 13187 Berlin.“
- Rückfragen: „Ich will nach Barcelona.“
- Nur Orte: „Welche Sehenswürdigkeiten gibt es rund um die Alfama in Lissabon?“

Komponenten einzeln: `curl -s localhost:8001/components`. Auswertung (Flug-Spezialist gegen direkten Toolaufruf, Routing des Orchestrators): `docker compose exec backend python manage.py agent_eval` (ohne Netz) oder mit `--model live`.

## Grenzen

- Der agentische Modus läuft nur mit Gemini (`langchain-google-genai`), nicht mit `LLM_PROVIDER=openai-compatible`.
- Ein Zug läuft als Thread im Backend-Prozess. Ein Neustart des Servers beendet ihn; er wird dann als verloren gemeldet und die Nachricht kann neu gesendet werden. Auf Cloud Run braucht das Backend dafür CPU auch außerhalb von Requests (`--no-cpu-throttling`).
- Die Prüfung der Zusammenfassung erkennt Budget-Aussagen an festen Wörtern; im Zweifel nimmt sie den Satz des Codes.
- Die Auswertung `agent_eval` misst den Flug-Spezialisten an fünf Fällen und das Routing an fünf Anfragen; zwei Live-Läufe sind keine Statistik.
