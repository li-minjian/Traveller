# MCP-Server: Werkzeuge für den Main-Agent

Ein kleiner Dienst, der Werkzeuge über das [Model Context Protocol](https://modelcontextprotocol.io) anbietet. Er rechnet nichts selbst: Er reicht Anfragen an den Places Service und den Journey Planner weiter und gibt dem LLM nur die Felder zurück, die es braucht. Der geführte Chat nutzt `search_places` und `find_location`, der agentische Modus ([docs/AGENTIC_MODE.md](../docs/AGENTIC_MODE.md)) alle sechs.

Versuchsstand im Branch `feature/experiment-places`. Wie der Main-Agent die Werkzeuge nutzt, steht in [docs/CONVERSATION.md](../docs/CONVERSATION.md).

## Werkzeuge

| Werkzeug | Eingaben | Fragt |
| --- | --- | --- |
| `search_places` | `kind` (`sights`, `restaurants`, `accommodation`), `latitude`, `longitude`; optional `radius_km`, `category`, `min_stars`, `cuisine`, `limit`, `offset`, `exclude_ids` | Places Service `POST /api/v1/place-searches/` |
| `find_location` | `query`, optional `near` | Journey Planner `POST /geocode` |
| `search_flights` | `origin`, `destination`, `departure_earliest`; optional `departure_latest`, `return_earliest`, `return_latest`, `travelers`, `max_price_eur`, `max_price_basis`, `max_stops` | Journey Planner `POST /plan` (Routenrechner: Paare bilden, filtern, sortieren) |
| `transit_connections` | Koordinaten von Start und Ziel, optional Namen; genau eins von `arrive_by`, `depart_after` | Journey Planner `POST /components/transit` (nur Fahrplan, keine Schätzung) |
| `taxi_estimate` | wie `transit_connections` | Journey Planner `POST /components/taxi` (immer Schätzung) |
| `plan_door_to_door` | `journey` (eine Option von `search_flights`); optional `travelers`, `home`, `stay`, `stay_price`, `budget`, `ways` | Journey Planner `POST /trip` (Wege zu und von den Flughäfen, Kosten, Budget, was fehlt) |

`find_location` meldet `demo_data: true`, wenn die Koordinaten aus der Ersatz-Adresssuche des Planners kommen (`GEOCODER=dummy`). Die Werkzeuge laufen als `async`-Funktionen in einem Worker-Thread, damit gleichzeitige Aufrufe nicht aufeinander warten.

`search_places` antwortet mit `status` (`ok`, `no_results`, `invalid`, `unavailable`), `places`, `total`, `offset`, `has_more`, `radius_km` und `query` (die Suche, wie sie verstanden wurde, um sie mit einem anderen `offset` zu wiederholen). Fehler kommen als Antwort zurück, nicht als Ausnahme, damit das LLM darauf reagieren kann.

## Start

Mit dem ganzen Stack:

```powershell
docker compose up --build --wait
```

Der Dienst hört im Compose-Netz auf `http://mcp-server:8000/mcp` und auf dem eigenen Rechner auf `http://localhost:8103/mcp`. `GET /health` meldet, ob er läuft.

| Variable | Standard | Bedeutung |
| --- | --- | --- |
| `PLACES_SERVICE_URL` | `http://places-service:8000` | Places Service |
| `JOURNEY_PLANNER_URL` | `http://journey-planner:8001` | Journey Planner |
| `TOOLS_TIMEOUT_SECONDS` | `15` | Zeitlimit je Anfrage an die beiden Dienste |

Kein Konto, kein Schlüssel.

## Technik

- Offizielles Python-SDK `mcp` (FastMCP), Transport „streamable HTTP“, zustandslos, Antworten als JSON.
- `src/tools.py`: die Logik der Werkzeuge als einfache Funktionen, ohne MCP. `src/server.py`: meldet sie als Werkzeuge an.
- Das Backend spricht mit einem eigenen kleinen Client (`backend/agent/toolbox.py`).

## Tests

```powershell
python -m unittest discover -s mcp-server/tests -t mcp-server
```

Die Tests prüfen `src/tools.py` mit nachgestellten Antworten der beiden Dienste und brauchen weder Netz noch das MCP-SDK. Der Durchstich `ci/stack-smoke.py` fragt den laufenden Dienst mit dem Client des Backends.

## Von Hand ausprobieren

```powershell
curl.exe -s -X POST http://localhost:8103/mcp -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" -d '{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/list\"}'
```
