# MCP-Server: Werkzeuge für den Main-Agent

Ein kleiner Dienst, der dem LLM des Main-Agents zwei Werkzeuge über das [Model Context Protocol](https://modelcontextprotocol.io) anbietet. Er rechnet nichts selbst: Er reicht Anfragen an den Places Service und den Journey Planner weiter und gibt dem LLM nur die Felder zurück, die es braucht.

Versuchsstand im Branch `feature/experiment-places`. Wie der Main-Agent die Werkzeuge nutzt, steht in [docs/CONVERSATION.md](../docs/CONVERSATION.md).

## Werkzeuge

| Werkzeug | Eingaben | Fragt |
| --- | --- | --- |
| `search_places` | `kind` (`sights`, `restaurants`, `accommodation`), `latitude`, `longitude`; optional `radius_km`, `category`, `min_stars`, `cuisine`, `limit`, `offset`, `exclude_ids` | Places Service `POST /api/v1/place-searches/` |
| `find_location` | `query`, optional `near` | Journey Planner `POST /geocode` |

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
