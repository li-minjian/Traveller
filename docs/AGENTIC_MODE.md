# Agentischer Modus: Orchestrator mit LangChain

Neben dem geführten Chat (Frage → Auswahl → Suchergebnis) gibt es einen zweiten Modus: Man beschreibt die Reise frei, ein **Orchestrator** wählt die nötigen Spezialagenten und Werkzeuge und antwortet mit einem **Vorschlag**. Fehlen Angaben, fragt er einmal gesammelt nach und macht in derselben Unterhaltung weiter. Gebucht, reserviert oder bezahlt wird nichts. Issue: #188 (Schritt 2). Grundlage ist die Zerlegung des Journey Planners in Komponenten und Routenrechner aus Schritt 1, siehe [PLANNER_COMPONENTS.md](PLANNER_COMPONENTS.md).

Der geführte Chat bleibt der Standard und ist ein eigener Pfad mit eigenen Daten (`planning/`, `agent/`). Ein Fehler im agentischen Modus berührt ihn nicht.

## Ablauf einer Nachricht

```
Nachricht ──lesen──▶ Brief ──fehlt etwas?──▶ Rückfragen (alle auf einmal)
                              └─vollständig─▶ Orchestrator (create_agent)
                                                 ├─ flight_specialist  (Agent: search_flights)
                                                 ├─ places_specialist  (Agent: find_location, search_places)
                                                 ├─ find_location, transit_connections, taxi_estimate
                                                 └─ plan_door_to_door  (Routenrechner)
                                              ──▶ PlanChoice (nur ids) ──▶ Vorschlag, vom Code gebaut
```

1. **Lesen** (`orchestrator.read_message`): ein Modellaufruf mit dem Schema `BriefUpdate` als einzigem Werkzeug. Das Ergebnis wird in den gespeicherten Brief der Unterhaltung gemischt; der Code prüft ihn (`brief.check`: Daten in der Vergangenheit, 1–9 Reisende).
2. **Rückfragen**: Fehlen Pflichtangaben (z. B. Start, Datum, Rückreise, Personen), kommt eine Antwort mit allen Fragen auf einmal. Die nächste Nachricht ergänzt den gespeicherten Brief.
3. **Orchestrator**: ein LangChain-Agent (`create_agent`) mit sechs Werkzeugen. Er entscheidet, was die Anfrage braucht: Eine Reise nimmt den Flug-Spezialisten, bei Bedarf den Orts-Spezialisten und `plan_door_to_door`; ein Weg vor Ort nur Geocoding, Fahrplan und Taxi; eine Frage nach Orten nur den Orts-Spezialisten.
4. **Vorschlag**: Der Orchestrator endet mit `PlanChoice` (ids und eine kurze Zusammenfassung). Den Vorschlag setzt der Code aus den gespeicherten Tool-Ergebnissen zusammen (`proposal.assemble`).

### Im Hintergrund

Ein Zug dauert live 10 bis 40 Sekunden, im schlimmsten Fall Zeitbudget plus ein Modell-Timeout (120 s). Deshalb läuft er nicht im Request (`agentic/turns.py`):

```
POST …/messages/            202  {"id", "status": "running", "steps": [{"ms": 0, "text": "Nachricht lesen"}]}
GET  …/turns/{turn_id}/     200  {"status": "running", "steps": [… "Flüge suchen: Berlin → Lisbon" …]}
GET  …/turns/{turn_id}/     200  {"status": "done", "result": {"user_message", "reply", "brief"}}
```

- Der POST startet den Zug in einem Thread des Backend-Prozesses und antwortet sofort (live 11–200 ms). Die Oberfläche fragt jede Sekunde nach und zeigt die Schritte („Flug-Spezialist beauftragt“, „Ort suchen: …“, „Routenrechner: Reise von Tür zu Tür“).
- Der Thread schreibt seine Schritte etwa jede Sekunde in die Tabelle `AgentTurn`; das ist zugleich sein Lebenszeichen. Nach 20 s ohne Lebenszeichen oder mit verlorener Lease gilt der Zug als verloren (`turn_lost`, z. B. nach einem Neustart des Servers) und gibt die Unterhaltung frei.
- Nach einem Neuladen der Seite zeigt `GET …/{id}/` den laufenden Zug (`running_turn`); die Oberfläche verfolgt ihn weiter.
- Höchstens `AGENTIC_MAX_PARALLEL_TURNS` Züge laufen gleichzeitig in einem Prozess (Standard 2); ein weiterer bekommt `503 agent_busy`. So bleiben die Request-Threads von gunicorn (`--threads 4`) für den geführten Chat und die Abfragen frei.
- Ein gescheiterter Zug (`agent_unavailable`, `internal_error`) speichert keine Nachricht; die Oberfläche behält den Text zum erneuten Senden.

## Dateien und Aufrufpfade

| Datei | Aufgabe |
| --- | --- |
| `backend/agentic/views.py` | `POST /api/v1/agent-conversations/`, `GET …/{id}/`, `POST …/{id}/messages/` (startet einen Zug), `GET …/{id}/turns/{turn_id}/` |
| `backend/agentic/turns.py` | ein Zug im Hintergrund: Lease, Zahl gleichzeitiger Züge, Fortschritt, verlorene Züge, Speichern |
| `backend/agentic/orchestrator.py` | `run_turn`: lesen, Rückfragen oder Orchestrator, Vorschlag; Prompt des Orchestrators |
| `backend/agentic/specialists.py` | Flug- und Orts-Spezialist: je ein eigener `create_agent` mit engem Ziel, eigenen Werkzeugen, eigenen Grenzen und strukturiertem Ergebnis (`FlightPick`, `PlacePick`) |
| `backend/agentic/toolkit.py` | die Werkzeuge als LangChain-Tools; jeder Aufruf geht über den MCP-Server und landet im Register |
| `backend/agentic/registry.py` | Register der Tool-Ergebnisse: Das Modell sieht nur ids (`L…` Ort, `F…` Flug, `P…` Platz, `T…` Fahrplan, `X…` Taxi, `R…` Reise) |
| `backend/agentic/proposal.py` | Vorschlag aus dem Register; Prüfung der Zusammenfassung |
| `backend/agentic/limits.py` | Zeitbudget, Aufruf-Grenzen, Wiederholung bei Rate-Limit und Serverfehler des Modells |
| `backend/agentic/lease.py` | Lease statt Zeilensperre: zwei Züge derselben Unterhaltung laufen nie gleichzeitig |
| `backend/agentic/brief.py` | was die Unterhaltung über die Reise weiß; Pflichtfelder; Fragen |
| `backend/agentic/chat_model.py` | das Chat-Modell (Gemini über `langchain-google-genai`) aus den LLM-Settings |
| `backend/agentic/evaluation.py`, `management/commands/agent_eval.py` | Spezialist gegen direkten Toolaufruf; Routing des Orchestrators |
| `mcp-server/src/server.py`, `tools.py` | Werkzeuge `search_flights`, `transit_connections`, `taxi_estimate`, `plan_door_to_door` (neu) neben `search_places`, `find_location` |
| `journey-planner/planner/trip.py` | `POST /trip`: Routenrechner von Tür zu Tür (Flug + Wege + Kosten + Budget) |
| `frontend/src/features/ChatPage.tsx` | Umschalter „Geführt / Agentisch“ |
| `frontend/src/features/agent/` | `AgentChat.tsx` (Verlauf, Eingabe), `ProposalView.tsx` (Vorschlag), `AgentBoundary.tsx` (Fehlergrenze) |

Aufrufpfad eines Werkzeugs, z. B. Fahrplan: `toolkit.transit_connections` → `McpToolBox.call("transit_connections")` → MCP-Server `tools.transit_connections` → Journey Planner `POST /components/transit` → `components/transit/TransitousClient` → Transitous.

## Werkzeuge über den MCP-Server

Alle sechs Werkzeuge laufen über den vorhandenen MCP-Server, nicht direkt gegen den Journey Planner. Gründe: Der geführte Chat nutzt ihn schon (gleicher Client `agent/toolbox.py`), die Werkzeuge sind damit auch für andere MCP-Clients da, und der Server gibt dem Modell nur die Felder, die es braucht. Der geführte Chat bietet seinem LLM weiter nur `search_places` und `find_location` an (`agent/conversation.py`, `GUIDED_TOOLS`).

Gemini ruft oft mehrere Werkzeuge auf einmal auf; LangGraph führt sie dann in Threads aus. Deshalb laufen die MCP-Werkzeuge als `async`-Funktionen mit `anyio.to_thread` (FastMCP würde einfache Funktionen in seiner Event-Loop nacheinander ausführen), Register und Zähler sind gegen gleichzeitige Zugriffe gesperrt, und jeder Spezialist arbeitet mit einer eigenen Sicht auf das Register (`Toolkit.fork`). Transitous lehnt mehrere gleichzeitige Anfragen mit HTTP 429 ab; der Fahrplan-Client fragt dann nach 0,5 s und 1 s noch einmal.

## Nur geprüfte Daten

- **Preise, Zeiten, Verfügbarkeit** kommen nur aus Tool-Ergebnissen. Das Modell nennt ids; Flugdaten, Reisende, Budget und Koordinaten setzt der Code aus Register und Brief ein. Eine id, die die eigene Suche eines Spezialisten nicht geliefert hat, wird nicht übernommen.
- **Die Zusammenfassung des Modells** ist reiner Text ohne Ziffern: Preise, Zeiten, Daten und Dauern zeigt der Vorschlag daneben aus den Tool-Ergebnissen. Enthält sie eine Ziffer, schreibt der Code die Zusammenfassung (`summary_source: "code"`). Ebenso, wenn ein Satz das Budget „eingehalten“ oder „überschritten“ nennt und die Budgetprüfung des Routenrechners das nicht sagt (live schrieb Gemini einmal „wird eingehalten“, obwohl der Hotelpreis fehlte). Vorher prüfte der Code jede Zahl gegen die Ergebnisse; das ließ Daten, Dauern und Rundungen durch und war fehleranfällig. In den beiden Live-Läufen nach der Änderung (Reise, Weg vor Ort) hielt sich Gemini an die Regel (`summary_source: "model"`).
- **Sichtbar markiert**: geschätzt (Taxi, Wege ohne Fahrplan), Demo-Daten (Demo-Flüge, Beispiel-Orte, Ersatz-Adresssuche), fehlend (z. B. Startadresse), nicht erreichbar (Dienst ausgefallen), nichts gefunden, bewusst nicht geplant (ohne Unterkunft).
- **Budget** prüft der Routenrechner (`within`, `over`, `unknown`, solange Preise fehlen).
- **Keine geratenen Eingaben**: Ohne genannte Startadresse wird kein Stadtzentrum als Zuhause genommen; der Weg zum Flughafen steht dann unter „Fehlt“.
- **Kein Buchen**: Jeder Vorschlag trägt „Nur ein Vorschlag: Es ist nichts gebucht, reserviert oder bezahlt.“

## Grenzen pro Nachricht

| Einstellung | Standard | Wirkung |
| --- | --- | --- |
| `AGENTIC_DEADLINE_SECONDS` | 90 | Zeitbudget. Danach kein neuer Modell- oder Toolaufruf; gezeigt wird, was gefunden wurde |
| `AGENTIC_MODEL_TIMEOUT_SECONDS` | 30 | ein Modellaufruf |
| `AGENTIC_TOOL_TIMEOUT_SECONDS` | 20 | ein Toolaufruf (MCP) |
| `AGENTIC_MAX_MODEL_CALLS` | 10 | Modellaufrufe des Orchestrators |
| `AGENTIC_MAX_TOOL_CALLS` | 16 | Toolaufrufe der ganzen Nachricht |
| `AGENTIC_SPECIALIST_MAX_MODEL_CALLS` / `…_TOOL_CALLS` | 4 / 3 | je Spezialist |
| `AGENTIC_MAX_PARALLEL_TURNS` | 2 | Züge, die gleichzeitig in einem Backend-Prozess laufen; darüber `503 agent_busy` |
| `AGENTIC_RUN_INLINE` | aus | Zug im Request statt im Hintergrund (nur für Tests) |

Obergrenze einer Nachricht: Zeitbudget plus ein Modell-Timeout. Ein Modellaufruf, den Gemini wegen seines Rate-Limits ablehnt (HTTP 429) oder der auf Googles Seite scheitert (HTTP 5xx, z. B. 504 `DEADLINE_EXCEEDED`), wird höchstens zweimal wiederholt (LangChains `ModelRetryMiddleware`), aber nur, solange Wartezeit und ein ganzer Aufruf noch ins Zeitbudget passen. Ein Werkzeug, das in einer Nachricht nicht erreichbar war, wird in derselben Nachricht nicht noch einmal gefragt.

Jeder Zug zählt die Tokens aller Modellaufrufe (`usage_metadata` des Anbieters, `input_tokens` / `output_tokens` in `run`); live brauchte eine Reise mit Hotel rund 14.000, ein Weg vor Ort rund 9.000 Tokens.

**Keine Transaktion während externer Aufrufe**: Der POST nimmt per `UPDATE … WHERE lease abgelaufen` eine Lease auf die Unterhaltung (Autocommit, keine Zeilensperre) und legt den Zug an. Der Thread ruft Modell und Werkzeuge ohne offene Transaktion auf; Fortschritt und Lebenszeichen sind einzelne `UPDATE`s. Danach speichert er Nutzernachricht, Antwort, Brief und Status in einer kurzen Transaktion und gibt die Lease zurück. Ein zweiter Zug derselben Unterhaltung bekommt solange `409 conversation_busy`. Ein Test (`BackgroundTests`) lässt den Zug im eigenen Thread laufen und prüft, dass kein Toolaufruf in einer Transaktion läuft.

**Betrieb**: Der Thread lebt im Backend-Prozess, die Grenze `AGENTIC_MAX_PARALLEL_TURNS` gilt je Prozess. Auf Cloud Run (`deploy/cloud-run-dev.sh` auf `feature/cloud-run-deployment`) braucht das Backend mit eingeschaltetem agentischen Modus CPU auch außerhalb von Requests (`--no-cpu-throttling`), sonst wird der Thread nach der 202-Antwort gedrosselt. Das Request-Timeout (dort 95 s) betrifft den Zug nicht mehr, weil jeder Request sofort antwortet. Eine Instanz, die Cloud Run herunterfährt, beendet ihre Züge; sie gelten dann als verloren und die Nachricht kann neu gesendet werden. Die Shared-DEV-Umgebung läuft mit `LLM_PROVIDER=offline`; dort ist der Modus aus.

Ohne Modell mit Werkzeugen (`LLM_PROVIDER` nicht `gemini` oder kein Schlüssel) oder ohne MCP-Server antwortet der Modus `503 agent_unavailable`; die Oberfläche sagt das und verweist auf den geführten Modus.

## Oberfläche

Im Kopf des Chats schaltet „Geführt / Agentisch“ um. Geführt ist der Standard. Der agentische Modus wird erst beim ersten Umschalten geladen; danach bleiben beide Modi eingehängt und behalten Verlauf, Eingabe und laufende Anfragen. Der agentische Modus hat eine eigene Fehlergrenze und eigene API-Aufrufe. Die Unterhaltung wird im Browser gemerkt (`localStorage`, `traveller.agentConversationId`). Links steht der Verlauf, rechts der Vorschlag: Ablauf von Tür zu Tür mit Zeiten und Preisen, Kosten und Budget, Markierungen und eine Zeile mit Modell- und Toolaufrufen, Dauer und Tokens. Solange ein Zug läuft, stehen unter der Nachricht die Sekunden und die Schritte des Agenten; der letzte ist hervorgehoben.

## Evaluation: Spezialist gegen direkten Toolaufruf

`python manage.py agent_eval [--model live] [--json datei]` vergleicht auf denselben Daten den Flug-Spezialisten mit einem direkten `search_flights`-Aufruf (strukturierte Felder der Anfrage, erste Option der Rangfolge des Routenrechners). Fünf Fälle mit Wunsch in Worten: nur direkt, früh ankommen, ohne Wunsch, Abflug ab 12 Uhr und direkt, Rückflug ab 10 Uhr. Bewertet gegen alle Optionen der ungefilterten Suche: passt die Wahl zum Wunsch, und ist sie die günstigste passende?

Ergebnis live (Gemini `gemini-3.5-flash`, Demo-Flugdaten über den MCP-Server, 8.12.2026, zwei Läufe mit gleichem Ergebnis):

| Weg | passt zum Wunsch | beste passende | Modellaufrufe | Toolaufrufe | Laufzeit (Median) |
| --- | --- | --- | --- | --- | --- |
| direkter Toolaufruf | 1/5 (nur „ohne Wunsch“) | 1/5 | 0 | 5 | 7 ms |
| Flug-Spezialist | 5/5 | 5/5 | 10 (2 je Fall) | 5 | 4,3–4,6 s |

Der Spezialist lohnt sich bei Wünschen, die keine Suchfelder sind (Ankunftszeit, Abflugfenster, Rückflugzeit). Für „nur direkt“ würde auch der direkte Aufruf reichen, wenn das Lesen der Nachricht `max_stops = 0` setzt. Ohne Wunsch bringt der Spezialist nichts außer zwei Modellaufrufen und rund 4 s. Der Lauf mit `--model scripted` (Standard, auch in den Tests) prüft nur das Werkzeug: Dort sind die Picks des Spezialisten vorgegeben.

## Evaluation: Routing des Orchestrators

`python manage.py agent_eval --suite routing [--model live]` prüft, ob der Orchestrator je Art der Anfrage die nötigen Werkzeuge nimmt und die unnötigen weglässt. Fünf Anfragen in Worten laufen als ganzer Zug gegen die festen Daten des nachgestellten MCP-Servers (`FakeMcp`), damit nur die Wahl des Modells sich ändert:

| Fall | erwartet | verboten |
| --- | --- | --- |
| Reise mit Hotel | Flug-Spezialist, Orts-Spezialist, `plan_door_to_door` | Fahrplan, Taxi |
| nur Flug, ohne Unterkunft | Flug-Spezialist | Orts-Spezialist, `search_places`, Fahrplan, Taxi |
| Weg vor Ort | `find_location`, Fahrplan, Taxi | Flug-Spezialist, `search_flights`, Orts-Spezialist, `search_places`, `plan_door_to_door` |
| Sehenswürdigkeiten | Orts-Spezialist | Flug-Spezialist, `search_flights`, Fahrplan, Taxi, `plan_door_to_door` |
| Angaben fehlen | Rückfragen, kein Werkzeug | alle |

Ein Fall besteht, wenn die Antwort die erwartete Art hat (Vorschlag oder Rückfragen), jedes erwartete Werkzeug lief und kein verbotenes. Was der Code selbst nachgeholt hat (`plan_door_to_door` nach `completed_by_code`), zählt nicht als Wahl des Modells.

Ergebnis live (Gemini `gemini-3.5-flash`, 8.12.2026, zwei Läufe): beide Male 5/5. Modellaufrufe 30 und 32, Toolaufrufe 17 und 18, Median 15,7 s und 12,5 s je Fall. Bei „nur Flug“ suchte das Modell zusätzlich einen Ort (`find_location`, erlaubt).

`python manage.py agent_eval` ohne `--suite` führt beide Auswertungen aus.

## LangChain gegenüber der eigenen Schleife

Der geführte Chat nutzt eine eigene Schleife (`llm.run_tools` in `backend/llm/base.py`, rund 40 Zeilen): ein Agent, Werkzeuge nacheinander, höchstens vier Runden, für Gemini, OpenAI-kompatible Modelle und den Offline-Ersatz.

Was LangChain hier bringt:

- **Agenten als Werkzeuge**: Die Spezialisten sind eigene `create_agent`-Agenten mit eigenem Prompt, eigenen Werkzeugen und eigenen Grenzen, die der Orchestrator wie Werkzeuge aufruft.
- **Strukturierte Ergebnisse** (`ToolStrategy` mit `FlightPick`, `PlacePick`, `PlanChoice`) samt erneutem Versuch bei Schemafehlern.
- **Grenzen als Middleware**: `ModelCallLimitMiddleware`, `ToolCallLimitMiddleware`, `ModelRetryMiddleware`; eigene Middleware für das Zeitbudget (`DeadlineMiddleware`).
- **Parallele Toolaufrufe** ohne eigenen Code.
- **Provider-Wechsel** über eine andere Chat-Model-Klasse.

Was es kostet:

- Rund 30 zusätzliche, gepinnte Pakete (`langchain`, `langchain-core`, `langgraph`, `langchain-google-genai` mit Abhängigkeiten) und schnelle Versionswechsel.
- Ein zweiter Gemini-Client neben `backend/llm/`.
- Eigenheiten, die man kennen muss: Jeder Middleware-Hook ist ein Graph-Schritt (Rekursionslimit), parallele Werkzeuge laufen in Threads (Thread-Sicherheit), kein eingebautes Zeitbudget.
- Fehlersuche durch die Graph-Schritte ist mühsamer als in einer eigenen Schleife.

Einschätzung: Für einen einzelnen Agenten mit zwei Werkzeugen (geführter Chat) bringt LangChain wenig. Für einen Orchestrator mit Unteragenten, strukturierten Ergebnissen und Grenzen spart es spürbar eigenen Code; die Prüfung der Daten (Register, Vorschlag aus Code, Zusammenfassung prüfen) muss man trotzdem selbst bauen.

**LangGraph direkt** (eigener Graph, Checkpointer, `interrupt`) ist nicht nötig: `create_agent` baut den Graphen schon. Das Weitermachen nach Rückfragen braucht keinen Checkpointer, weil der Brief mit der Unterhaltung in der Datenbank liegt und der Orchestrator erst mit vollständigem Brief startet. Ein Zug wartet nie mitten in den Werkzeugen auf den Nutzer. LangGraph würde nötig für lange, unterbrechbare Abläufe (z. B. Freigabe vor einer Buchung) oder echte Mehrschritt-Workflows mit Verzweigungen über mehrere Nachrichten.

## Live getestet (8.12.2026)

| Dienst | live? | Bemerkung |
| --- | --- | --- |
| Gemini (`gemini-3.5-flash`, Vertex-Express-Endpunkt) | ja | `gemini-3.6-flash` antwortete für diesen Schlüssel mit 404; die Worktree-`.env` nutzt 3.5. Einmal HTTP 429 (Rate-Limit), einmal 504 `DEADLINE_EXCEEDED` im letzten Orchestrator-Aufruf → Wiederholung für beide eingebaut |
| Transitous (Fahrplan) | ja | echte Verbindungen in Berlin (S41, RB24, M4) und Lissabon (Buslinien 783, 711); Fahrplan nur für die nächsten Wochen, für Mai 2027 „nichts gefunden“ → geschätzter Weg, markiert |
| Photon (Adresssuche, auch Grundlage der Live-Ortssuche) | nein | Zeitüberschreitung von Host und Container (20 s). Ersatz: `GEOCODER=dummy` und `PLACES_SOURCE=sample`, beides im Vorschlag als Demo-Daten markiert. Ein Lauf mit Photon-Ausfall zeigte „Nicht erreichbar: Ortssuche“ statt eines erfundenen Hotels |
| Flight Service (Travelpayouts) | nein | kein Token; Demo-Flüge, markiert |
| MCP-Server, Journey Planner, Places Service | ja (lokaler Stack) | |

Gelaufene Szenarien über die echte API mit Gemini:

| Szenario | Ergebnis | Dauer | Modell / Tool / Spezialisten |
| --- | --- | --- | --- |
| Reise Berlin → Lissabon mit Hin- und Rückflug, Hotel, Wegen (Browser) | 7 Teile von Tür zu Tür, Wege aus dem Fahrplan, Budget „noch nicht sicher“ (Hotelpreis fehlt) | 24 s | 11 / 5 / 2 |
| Weg vor Ort (Rua Augusta → Flughafen Lissabon) | nur Geocoding, Fahrplan, Taxi; Taxi als Schätzung | 9 s | 4 / 4 / 0 |
| Sehenswürdigkeiten Alfama | nur der Orts-Spezialist | 10 s | 6 / 2 / 1 |
| Rückfrage: „Ich will nach Barcelona.“ | vier Fragen auf einmal, dann Vorschlag in derselben Unterhaltung | 2 s + 15 s | 1, dann 6 / 3 / 1 |
| Keine Ergebnisse (Berlin → Reykjavik) | „Fehlt: Flug“, „Nichts gefunden: Flugsuche“ | 16 s | 5 / 2 / 1 |
| Ausfall (Places Service gestoppt) | Flüge und Wege geplant, „Nicht erreichbar: Ortssuche“, Unterkunft unter „Fehlt“ | 37 s | 13 / 7 / 2 |

Nach dem Umbau auf Züge im Hintergrund (8.12.2026 abends):

| Szenario | POST | Zug | Schritte | Modell / Tool / Spezialisten | Tokens |
| --- | --- | --- | --- | --- | --- |
| Reise Berlin → Lissabon mit Hotel | 202 nach 197 ms | 39,6 s | 10 (lesen, planen, beide Spezialisten, Orte, Flüge, Unterkünfte, Routenrechner, zusammenstellen) | 9 / 5 / 2 | 11.293 ein, 2.618 aus |
| Weg vor Ort | 202 nach 11 ms | 18,2 s | 7 | 4 / 4 / 0 | 7.092 ein, 1.886 aus |
| Rückfrage „Ich will nach Barcelona.“ | 202 nach 11 ms | 1,8 s | 1 | 1 / 0 / 0 | 699 ein, 86 aus |

## Tests und Ausprobieren

```
docker compose exec -e LLM_PROVIDER=offline -e LLM_API_KEY= backend python manage.py test agentic
docker compose exec backend python manage.py agent_eval                 # reproduzierbar, ohne Netz
docker compose exec backend python manage.py agent_eval --model live    # mit Gemini (Flüge auch über den MCP-Server)
docker compose exec frontend npx vitest run tests/agentChat.test.tsx
```

Die Backend-Tests nutzen ein Skript-Modell und einen nachgestellten MCP-Server (`agentic/testing.py`), auch für parallel laufende Spezialisten, das Rate-Limit und Serverfehler des Modells. Die meisten View-Tests laufen mit `AGENTIC_RUN_INLINE`; `BackgroundTests` startet den Zug im eigenen Thread und prüft 202, Fortschritt, `running_turn`, `409`, `agent_busy`, das Ergebnis und dass kein Toolaufruf in einer Transaktion läuft. Die Frontend-Tests (`tests/agentChat.test.tsx`) prüfen Standardmodus, Erhalt beider Zustände, Rückfragen in derselben Unterhaltung, die Anzeige des Vorschlags mit Tokens, die Schritte eines laufenden Zugs, das Weiterverfolgen nach einem Neuladen, einen gescheiterten Zug und dass Fehler des agentischen Modus den geführten Chat nicht berühren.

## Offene Punkte

- Photon war während der Tests nicht erreichbar; die Live-Ortssuche hängt ganz daran.
- Flugdaten sind Demo-Daten, bis ein Travelpayouts-Token gesetzt ist.
- Gemini scheiterte zweimal auf seiner Seite: einmal ein Spezialist nach 28 s (der Orchestrator startete ihn neu), einmal der letzte Orchestrator-Aufruf mit 504 nach rund 40 s (Vorschlag aus den gefundenen Teilen, „Planung unterbrochen“ markiert). Solche Fehler (5xx) werden jetzt im Zeitbudget wiederholt; ein solcher Lauf kann dadurch bis an das Zeitbudget heranreichen.
- Hotelpreise gibt es in keiner Quelle; das Budget bleibt daher bei Reisen mit Unterkunft „noch nicht sicher“.
- Die Züge laufen als Threads im Backend-Prozess. Das passt zu einer Instanz mit einem gunicorn-Worker; bei mehreren Instanzen gilt `AGENTIC_MAX_PARALLEL_TURNS` je Instanz, und für viele gleichzeitige Züge wäre eine Warteschlange mit eigenem Worker (z. B. Cloud Tasks) der nächste Schritt.
- Nur Gemini: Für OpenAI-kompatible Modelle bräuchte `chat_model.py` eine zweite Chat-Model-Klasse; das ist ohne Schlüssel nicht live prüfbar und deshalb nicht eingebaut.
