# Das Gespräch: wer führt, wer rechnet

Stand: Versuchsbranch `feature/experiment-places`. Diese Seite beschreibt, wie der Main-Agent nach der Wahl des Flugs das Gespräch führt, welche Werkzeuge das LLM dafür hat und was fest im Code bleibt.

## Kurz gesagt

- **Das LLM führt das Gespräch.** Es reagiert auf die Nachricht, fragt von sich aus nach dem, was noch offen ist, und sucht über Werkzeuge nach Unterkünften, Restaurants und Sehenswürdigkeiten.
- **Der Code rechnet und speichert.** Flüge, Wege, Zeiten, Preise und Einträge kommen aus dem Journey Planner und den Diensten. Das LLM bekommt sie nur zu sehen und darf sie nicht selbst schreiben.
- **Fällt das LLM oder der Werkzeug-Server aus,** antwortet der Agent mit den festen Texten und Fragen wie bisher.

## Zwei Betriebsarten

| | Geführt vom LLM | Feste Fragen |
| --- | --- | --- |
| Wann | LLM kann Werkzeuge (Gemini), `MCP_SERVER_URL` gesetzt, `AGENT_MODE` nicht `form` | Offline-Ersatz, eigenes Modell ohne Werkzeuge, `AGENT_MODE=form`, oder Rückfall |
| Nächste Frage | schreibt das LLM, passend zum Gespräch | feste Reihenfolge: Startadresse, Unterkunft |
| Suche nach Orten | LLM ruft Werkzeuge auf | Code liest feste Angaben aus der Nachricht |
| Tests | Fake-LLM mit Werkzeugaufrufen | Offline-Ersatz |

Beide gelten erst, **nachdem ein Flug gewählt ist**. Die Flugsuche davor läuft unverändert.

## Ein Zug im geführten Gespräch

```text
Nachricht
  │
  ▼
1. LLM liest die Nachricht (wie bisher): Adresse, Nummer, Uhrzeit, Tag, Änderung …
  │
  ▼
2. Code führt aus, was eindeutig ist: Flug wählen, Adresse suchen, Wege planen,
   Ort eintragen, Uhrzeit setzen, streichen, verschieben. → Fakten als feste Zeilen
  │
  ▼
3. LLM bekommt die Lage (Reise, Tage, offene Punkte, was gerade getan wurde)
   und darf Werkzeuge aufrufen: search_places, find_location, note_topic
  │
  ▼
4. LLM schreibt zwei kurze Teile: einen Satz zur Nachricht, dann die nächste Frage.
   Dazwischen setzt der Code die Fakten und die Liste der Orte.
```

Die Antwort sieht dann so aus:

```text
Ich habe das Pestana Rua Augusta als Unterkunft eingetragen.      ← LLM
Unterkunft: Pestana Rua Augusta, Rua do Comércio, 1100-150 …      ← Code
Zur Unterkunft gibt es diese Möglichkeiten: …                     ← Code (Planner)
— Deine Tage —                                                    ← Code
Möchtest du schon etwas für deine Tage in Lissabon planen?        ← LLM
```

## Was das LLM weiß und was es nicht darf

Das LLM bekommt bei jedem Zug die **Lage** als Daten (`conversation.situation`):

- die Reise und die Flugzeiten, die Tage des Aufenthalts mit ihren Einträgen,
- die Unterkunft und die Startadresse, falls bekannt,
- **offene Punkte** in der Reihenfolge ihrer Wichtigkeit: Unterkunft, Einträge ohne Uhrzeit, leere Tage (freiwillig), Startadresse (freiwillig),
- was der Nutzer abgelehnt hat (`topic_notes`), damit nicht noch einmal gefragt wird,
- was der Code in diesem Zug getan hat und was er nicht verwenden konnte,
- die letzte Liste von Orten, damit „zeig mir andere“ dieselbe Suche fortsetzt.

Regeln, die der Code durchsetzt:

- **Keine eigenen Zahlen.** Nennt das LLM einen Geldbetrag oder eine Uhrzeit, die nicht in den Fakten steht, wird sein Text durch den festen Satz ersetzt.
- **Keine erfundenen Koordinaten.** Eine Suche ist nur um einen Punkt erlaubt, den die Reise schon kennt (Unterkunft, Flughafen, ein Eintrag) oder den `find_location` gerade geliefert hat.
- **Orte nur aus der Suche.** Die Liste, die Karten und die Preis-Links baut der Code aus der Antwort des Werkzeugs.
- **Braucht der Code eine Angabe** (Uhrzeit für einen Eintrag, Tag für einen gewählten Ort), muss das LLM genau danach fragen (`must_ask`).

## Werkzeuge (MCP)

Der Dienst `mcp-server` bietet zwei Werkzeuge über das Model Context Protocol an (siehe [mcp-server/README.md](../mcp-server/README.md)):

| Werkzeug | Wozu | Fragt |
| --- | --- | --- |
| `search_places` | Unterkünfte, Restaurants, Sehenswürdigkeiten um einen Punkt; mit `offset` für „andere“, `min_stars`, `category`, `cuisine`, `radius_km` | Places Service |
| `find_location` | Koordinaten zu einem Namen („Alfama“, „Flughafen“, eine Straße) | Journey Planner `/geocode` |

Ein drittes Werkzeug, `note_topic`, gehört dem Backend selbst: Damit merkt sich das LLM, dass der Nutzer etwas nicht möchte („darum kümmere ich mich selbst“).

**Wege rechnet weiter nur der Journey Planner.** Das LLM hat kein Werkzeug für Wege, Zeiten oder Preise.

Das Backend spricht MCP mit einem kleinen eigenen Client (`backend/agent/toolbox.py`, nur Standardbibliothek). Die Werkzeuge werden dem LLM als Funktionen angeboten (`backend/llm/gemini.py`, `run_tools`), höchstens vier Runden pro Zug.

## Wege als Fragen zum Anklicken

Plant der Agent einen Weg, schickt er die Möglichkeiten zusätzlich als Daten mit (`reply.choices`). Dieselben Fragen stehen mit dem aktuellen Stand im Reiseplan (`itinerary.way_choices`). Die Oberfläche zeigt sie als **angeheftete Frage** über dem Eingabefeld: eine Frage nach der anderen, der geplante Weg ist vorgewählt.

```json
"choices": [{
  "kind": "access",
  "title": "Wie möchtest du zum Flughafen kommen?",
  "advice": null,
  "options": [
    {"key": "option:1", "mode": "transit", "label": "08:39–09:15 Uhr · 36 min · 1 Umstieg · S9, FEX", "chosen": true},
    {"key": "mode:taxi", "mode": "taxi", "label": "Taxi: 08:40–09:20 Uhr · 40 min · etwa 63,00 € insgesamt (geschätzt)", "chosen": false}
  ]
}]
```

Ein Klick geht als `fields.way_choices` zurück, zum Beispiel `{"access": "mode:taxi", "return_egress": "option:2"}`, und zählt wie „Taxi“ oder „Variante 2“ in Worten. Die Antwort bestätigt, was jetzt geplant ist. Ungültige Angaben lehnt das Backend als Ganzes mit 400 ab.

### Die Frage geht nicht verloren

- **Angeheftet statt im Verlauf.** Die Frage hängt über dem Eingabefeld und bleibt dort, auch wenn der Nutzer etwas anderes schreibt. Beim Schreiben klappt sie zu einer Zeile zusammen („2 open questions“).
- **Nichts wartet auf die Antwort.** Der geplante Weg gilt, solange niemand etwas anderes wählt. Der Agent macht mit dem Gespräch weiter.
- **Antworten:** eine Möglichkeit wählen und „Use this way“, oder „Keep as planned“. Beides erledigt die Frage.
- **Schließen mit dem X:** alle offenen Fragen sind weg, der Plan bleibt, wie er ist. An der Nachricht im Chat steht dann „The plan stays as it is.“ mit dem Knopf **Ask again**; am Weg im Plan gibt es **Other ways**.
- **Merken:** Welche Frage erledigt ist, merkt sich der Browser je Sitzung (`localStorage`, Schlüssel `traveller.questions.<Sitzung>`). Ändern sich die Möglichkeiten eines Wegs (andere Adresse, anderer Flug), ist es eine neue Frage und sie erscheint wieder.

### Klicks stehen als Satz im Chat

Jeder Klick, der den Plan ändert, wird als Nachricht des Nutzers gespeichert, in Worten: „Zum Flughafen nehme ich ein Taxi.“, „Am Dienstag, 15.12. starte ich an der Unterkunft.“, „‚Castelo de São Jorge‘ am Dienstag, 15.12. um 10:00 Uhr.“ So liest sich der Verlauf später wie ein Gespräch, und das LLM sieht im nächsten Zug, was geklickt wurde. Den Satz schreibt der Code (`door_to_door.click_text`, `day_plan.click_text`).

## Wo ein Tag beginnt und endet

Der Agent nimmt nicht mehr an, dass ein Tag an der Unterkunft beginnt und dort endet. Solange der Nutzer nichts dazu sagt, gibt es nur die Wege **zwischen** den Einträgen.

- Der Plan zeigt dafür zwei Hinweise am Tag: „How you get to … is open“ und „What comes after … is open“.
- Das LLM bekommt den Tag als offenen Punkt (`day_ends`) und darf **einmal** fragen, ob der Nutzer an der Unterkunft startet und danach dorthin zurückgeht.
- Antworten im Chat: „Ich gehe vom Hotel aus hin“, „Danach gehe ich zurück ins Hotel“, „Am 15. starte ich doch woanders“. Oder ein Klick auf den Hinweis im Plan.
- Ausnahme: Am Ankunftstag beginnt der Tag an der Unterkunft, am Tag des Rückflugs endet er dort. Das folgt aus den Wegen vom und zum Flughafen.

Mehr dazu in [DAY_PLAN.md](DAY_PLAN.md#wege-am-tag).

## Zu Fuß statt Taxi

- Für kurze Wege (bis 20 Minuten) plant der Planner den **Fußweg**. Ein Taxi wird nur angeboten, nie von selbst eingeplant.
- Der Fußweg steht bis 30 Minuten als Möglichkeit in der Auswahl.
- Neue Verkehrsart `walk`: „Zum Flughafen gehe ich zu Fuß“.

## Suche fortsetzen und eingrenzen

- „Zeig mir andere“: dieselbe Suche mit `offset`. Der Places Service merkt sich das Gebiet für einige Minuten, damit die zweite Seite zur ersten passt.
- „In der Nähe vom Flughafen“, „in Alfama“: `find_location` oder ein bekannter Punkt als neue Mitte.
- „Mit 4 Sternen“: `min_stars`. Sterne gibt es nur, wo sie in OpenStreetMap eingetragen sind.
- Die Antwort nennt den Suchradius (`suggestions.radius_km`); die Karte zeigt ihn als Kreis.
- Eine Liste kann **ohne Tag** kommen (`suggestions.date: null`). Wählt der Nutzer daraus, fragt der Agent nach dem Tag.

## Einstellungen

| Variable | Wert | Bedeutung |
| --- | --- | --- |
| `MCP_SERVER_URL` | `http://mcp-server:8000/mcp` (Compose setzt das) | Wo das Backend die Werkzeuge findet. Leer: feste Fragen. |
| `MCP_TIMEOUT_SECONDS` | `20` | Wie lange ein Werkzeugaufruf dauern darf. |
| `AGENT_MODE` | `agent` (Standard), `auto` oder `form` | Dieses Dokument beschreibt `auto`. `agent` steht in `docs/AGENT_MODE.md`. `form` schaltet das geführte Gespräch ab. |

## Wo was im Code steht

| Datei | Inhalt |
| --- | --- |
| `backend/agent/conversation.py` | Lage, Werkzeuge, Prüfung der LLM-Antwort |
| `backend/agent/toolbox.py` | MCP-Client |
| `backend/agent/main_agent.py` | `_led_by_llm`, Rückfall auf die festen Texte |
| `backend/agent/prompts.py` | `conversation_system` |
| `backend/agent/door_to_door.py` | `choices_for`, `way_answers`, Verkehrsart `walk` |
| `backend/llm/base.py`, `gemini.py`, `fake.py` | `run_tools`, Funktionsaufrufe |
| `mcp-server/` | die beiden Werkzeuge |
| `backend/agent/day_plan.py` | Klicks im Plan (`day_ends`, `entry`), `click_text` |
| `frontend/src/features/chat/WayChoices.tsx` | angeheftete Frage |
| `frontend/src/features/chat/route.ts` | Hinweise im Zeitstrahl (`addHints`), offene Ideen |
| `frontend/src/features/chat/messageBlocks.ts` | Überschriften, Text ohne Wegliste |

## Tests

| Was | Wo |
| --- | --- |
| Geführtes Gespräch, Rückfall, MCP-Client, Werkzeugschleife | `backend/agent/test_conversation.py` |
| Wege per Klick, Fußweg, Klick als Satz im Chat | `backend/agent/test_way_choices.py` |
| Anfang und Ende eines Tags, Klicks im Plan | `backend/agent/test_day_ends.py` |
| Nachfrage nach der Uhrzeit | `backend/agent/test_day_time.py` |
| Werkzeuge | `mcp-server/tests/test_tools.py` |
| Suche fortsetzen | `domain-services/services/places-service/tests/test_search.py` |
| Angeheftete Frage: wählen, zuklappen, schließen | `frontend/tests/wayChoices.test.tsx` |
| Ignorierte Frage, offene Ideen, Hinweise, Klicks im Plan | `frontend/tests/chat.test.tsx`, `frontend/tests/route.hints.test.ts` |
| Durchstich im ganzen Stack | `ci/stack-smoke.py` |

Die automatischen Tests laufen ohne echtes LLM. Mit dem echten Modell wurden ganze Gespräche von Hand durchgespielt; das ersetzt keine Tests, weil das Modell jedes Mal etwas anders antwortet.

## Bekannte Grenzen

- **Ein Ding pro Nachricht.** „Die 1 am Montag und die 3 am Dienstag“ trägt nur den ersten Ort ein; der Agent sagt, dass der zweite noch offen ist.
- **Eigene Modelle** (`openai-compatible`) können noch keine Werkzeuge: dort gelten die festen Fragen.
- **Keine Preise, freien Zimmer oder Bewertungen** in den Daten. „Check prices“ öffnet nur eine Suche bei Booking.com.
- **Wege am Tag** laufen von Eintrag zu Eintrag, auch wenn dazwischen viele Stunden liegen.
- **Erledigte Fragen merkt sich nur der Browser.** In einem anderen Browser sind die Fragen wieder offen.
- **Antwortzeit:** zwei LLM-Aufrufe und bis zu vier Werkzeugrunden, meist 8 bis 20 Sekunden.
- **Der Suchbereich** lässt sich auf der Karte ansehen, aber noch nicht dort verschieben.
- Das LLM hält sich nicht immer an jede Stilregel (zum Beispiel wertende Wörter). Zahlen und Zeiten sind davon nicht betroffen, weil der Code sie prüft.
