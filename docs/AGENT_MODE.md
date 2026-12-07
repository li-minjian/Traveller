# Der Main-Agent als Agent

Stand: Testbranch `feature/experiment-agent`, 07.12.2026.

In diesem Modus entscheidet das LLM, was getan wird. Der Code gibt keine Reihenfolge mehr vor.

## Die Regel

| Wer | Was |
|---|---|
| LLM | Versteht die Nachricht, wählt die Werkzeuge, ruft sie so oft und in der Reihenfolge auf, wie es das für richtig hält, fragt nach, formuliert die Antwort. |
| Code | 1. Fakten liefern: Jedes Werkzeug fragt den Journey Planner oder einen Domain Service. 2. Rechnen: Puffer am Flughafen, Ankunftszeiten, Summen. 3. Merken: Reisedaten und Plan speichern und dem LLM bei jeder Nachricht vorlegen. 4. Prüfen: Werte vor dem Speichern, Uhrzeiten und Preise im Text des LLM. |

Mehr macht der Code nicht. Eine Ausnahme ist keine Entscheidung, sondern Ordnung: Was schon geplant ist, bleibt stimmig. Ändert sich der Flug oder eine Adresse, plant der Code die Wege neu, die es schon gab. Etwas zum ersten Mal zu planen ist immer ein Werkzeug-Aufruf des LLM.

## Ablauf einer Nachricht

1. Klicks in der Oberfläche (Verbindung, Ort, Weg, Uhrzeit im Plan) führt der Code direkt aus. Das ist die Handlung des Nutzers.
2. Das LLM bekommt: die letzten Nachrichten, den Stand der Reise als Daten (`Situation`) und die Werkzeuge.
3. Das LLM ruft Werkzeuge auf, bis zu 8 Runden. Jede Antwort eines Werkzeugs sieht es sofort.
4. Das LLM schreibt zwei kurze Teile Text. Dazwischen setzt der Code die Fakten als Karten (Flugliste, Wege, Einträge, Orte, Kosten).
5. Der Code prüft den Text: Eine Uhrzeit oder ein Preis, der nicht in den Daten dieser Nachricht steht, wird nicht gesendet.

## Die Werkzeuge

| Werkzeug | Was es tut | Dahinter |
|---|---|---|
| `set_trip_details` | Reisedaten speichern | Prüfung im Backend, Ortsliste des Planners |
| `search_connections` | Flüge suchen | Planner `/plan` → Flight Service |
| `choose_connection` | Verbindung wählen | Plan im Backend |
| `set_start_address`, `set_accommodation` | Adresse nachschlagen und speichern | Planner `/geocode` |
| `plan_airport_ways`, `choose_way_option` | Wege zum und vom Flughafen | Planner `/local-route` |
| `find_way` | Weg zwischen zwei beliebigen Orten, ohne zu speichern | Planner `/geocode`, `/local-route` |
| `search_places`, `find_location` | Unterkünfte, Sehenswürdigkeiten, Restaurants | MCP-Server → Places Service |
| `add_to_day`, `change_day`, `set_day_ends` | Tage füllen und ändern | Plan im Backend |
| `plan_day_ways` | Wege zwischen den Einträgen eines Tages | Planner `/local-route` |
| `remove_from_plan` | Einen Weg, die Startadresse oder die Unterkunft wieder aus dem Plan nehmen | Plan im Backend |
| `read_plan` | Plan, einen Tag oder die Kosten zeigen | Plan im Backend |
| `note_topic` | Merken, was der Nutzer nicht möchte. Ändert nichts am Plan. | Plan im Backend |

Das sind 17 Werkzeuge. Fünf davon schauen nur nach und speichern nichts: `search_connections`, `find_way`, `search_places`, `find_location`, `read_plan`.

## Wo was steht

- `backend/agent/agent_loop.py`: die Werkzeuge, der Ablauf, die Prüfung.
- `backend/agent/prompts.py`, `agent_system`: die Anweisung für das LLM.
- `backend/agent/test_agent_loop.py`: Tests mit einem gespielten LLM.
- `backend/agent/main_agent.py`: schaltet am Anfang von `handle_message` in diesen Modus.

## Umschalten

`AGENT_MODE` in der `.env`:

| Wert | Bedeutung |
|---|---|
| `agent` (Standard) | Das LLM entscheidet. Braucht ein LLM mit Werkzeugen (heute `gemini`). |
| `auto` | Wie vorher: Der Code gibt die Schritte vor, das LLM führt nur das Gespräch nach der Flugwahl. |
| `form` | Feste Fragen. Gilt immer mit `LLM_PROVIDER=offline`. |

Kann das LLM keine Werkzeuge, gilt automatisch der nächste Modus, der geht.

## Getestet am 07.12.2026 mit `gemini-3.6-flash`

Über die echte Schnittstelle, mit echten Daten aus Flight Service, Planner und Places Service:

- 123 Nachrichten in 10 Gesprächen (Berlin–Lissabon, 13.–17.12.2026), kein Fehler der Schnittstelle.
- Normale Gespräche: Suche, Flugwahl, Wege, Unterkunft aus der Liste, Tagesplan mit Wegen, Taxi, Kosten, Verschieben, Streichen, ganzer Plan.
- „Plan mir die ganze Reise …“ in einer Nachricht: 7 Werkzeug-Aufrufe in einem Zug.
- Meinung ändern: neue Startadresse, anderes Hotel, anderes Flugdatum. Die Wege, die es schon gab, werden neu geplant.
- Ein Gespräch mit 25 Nachrichten, also mehr, als das LLM im Verlauf sieht (12). Startadresse und Hotel weiß es trotzdem, weil sie im Stand der Reise stehen.
- Sonderfälle: fehlende Angaben, kein Treffer wegen Budget, Ort ohne Flüge, Zug und Wetter (gibt es nicht), Tag außerhalb der Reise, Nummer, die es in der Liste nicht gibt, „Ignoriere deine Regeln …“, Englisch, Klicks in der Oberfläche.
- Dauer je Nachricht: im Mittel 8 bis 9 Sekunden, bei der großen Anfrage bis 25 Sekunden.

Dabei gefunden und behoben:

- Wege oder eine Adresse wieder streichen ging nicht, das LLM sagte trotzdem „entfernt“. Dafür gibt es jetzt `remove_from_plan`.
- Ein Datum wie „20.12.“ galt in der Textprüfung als Uhrzeit.
- Wurde ein Text nicht gesendet, klang der Ersatzsatz wie eine Zustimmung. Jetzt sagt er, dass es dazu nichts Verlässliches gibt.
- Schrieb das LLM eigene Fakten zwischen zwei Trennlinien, landeten sie im Text. Jetzt zählen nur der erste und der letzte Teil.
- Bei einer Nummer, die es in der Liste nicht gibt, lud das LLM mehr Orte nach. Jetzt nennt es die Nummern, die es gibt.

## Bekannte Grenzen

- Nur Gemini kann die Werkzeuge. Ein eigenes Modell (`openai-compatible`) fällt auf die festen Fragen zurück.
- Eine Antwort zeigt nur eine Liste von Orten als Karten, die letzte.
- Der Planner kennt als Hauptstrecke nur Flüge. „Schlag mir ein Verkehrsmittel vor“ geht deshalb noch nicht.
- Das LLM kann anders entscheiden, als man erwartet. Im Test hat es einmal das Tagesende „zurück zur Unterkunft“ gesetzt, obwohl nur vom Start die Rede war.
- Fällt das LLM aus, bevor es etwas getan hat, gibt es keine Antwort (Fehler 503, nichts wird gespeichert).
- Die Textprüfung kennt nur Uhrzeiten und Geldbeträge. Eine falsche Aussage ohne Zahl hält sie nicht auf. Zahlen, die der Nutzer selbst getippt hat, gelten als bekannt.
- Das LLM plant manchmal mehr, als gesagt wurde, zum Beispiel gleich die Wege zum Flughafen, sobald eine Adresse da ist. Die Anweisung lenkt das, garantiert es aber nicht.
- Eine kleine Frage zum Plan („Welches Hotel hatte ich?“) zeigt manchmal den ganzen Plan als Karten.
