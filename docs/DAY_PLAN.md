# Tage planen: Termine, Sehenswürdigkeiten, Restaurants

> **Stand:** erste Version auf dem Testbranch `feature/experiment-places`. Sie baut auf [DOOR_TO_DOOR.md](DOOR_TO_DOOR.md) auf und ist wie diese noch nicht für `main` gedacht.

Sobald eine Verbindung gewählt ist, kann der User die Tage am Ziel füllen: eigene Termine eintragen, sich Sehenswürdigkeiten oder Restaurants zeigen lassen und einen Ort in einen Tag übernehmen.

**Was geht:** Termine mit Uhrzeit und Ort, Listen von Sehenswürdigkeiten und Restaurants rund um einen Ort, Übernahme per Klick oder im Chat, Anzeige im Plan und auf der Karte.
**Was noch nicht geht:** ein ganzer Tagesvorschlag („was wäre ein guter Plan?“), Wege zwischen den Einträgen, Einträge ändern oder löschen, Eintrittspreise in der Kostenübersicht.

## Ablauf

| User | Was passiert | Plan und Karte |
| --- | --- | --- |
| „Am 14.12. habe ich von 10 bis 18 Uhr eine Konferenz im Centro Cultural de Belém“ | Der Termin wird für den Tag eingetragen, der Ort über die Adresssuche gefunden. | Tag 14.12.: Termin mit Punkt auf der Karte |
| „Welche Restaurants gibt es danach in der Nähe?“ | Der Agent sucht rund um den Termin und zeigt sechs Restaurants als Karten: Küche, Entfernung, Öffnungszeiten, Website. | Die sechs Orte erscheinen nummeriert auf der Karte |
| „Das zweite um 19 Uhr“ oder Klick auf **Add to day** | Das Restaurant wird für 19:00 bis 20:30 Uhr eingetragen. | Tag 14.12.: zweiter Eintrag |
| „Was kann ich mir am 15.12. ansehen?“ | Sehenswürdigkeiten rund um die Unterkunft, die bekanntesten zuerst, mit Bild und Kurztext. | Karten im Chat, Punkte auf der Karte |
| „Nummer 1 um 10 Uhr“ | Die Sehenswürdigkeit steht im Tag, mit Bild, Text, Öffnungszeiten und Links. | Tag 15.12.: ein Eintrag |

## Wer macht was

```
Frontend ──► Backend (Main-Agent) ──► Journey Planner ──► Places Service ──► Photon, OpenStreetMap,
                    │                    POST /place-search                    Wikidata, Wikipedia
                    └──► LLM (liest die Nachricht, schreibt einen Satz)
```

- **Der Code entscheidet**, was gesucht wird, wo und für welchen Tag, und schreibt jeden Namen, jede Entfernung und jede Öffnungszeit in die Antwort.
- **Das LLM liest** nur, was der User will, und schreibt einen Satz drumherum. Es erfindet keine Orte.
- **Keine Bewertungen:** Die Quellen kennen keine. Der Agent nennt deshalb keinen Ort „gut“ oder „am besten“ und sagt bei Restaurants dazu, dass die Liste nach Entfernung sortiert ist.

Der Places Service ist ein eigener Container wie der Flight Service; er braucht keinen Token. Alles dazu steht in seiner [README](../domain-services/services/places-service/README.md).

## Wo gesucht wird

In dieser Reihenfolge, die erste zutreffende Regel gilt (`_center` in [`backend/agent/day_plan.py`](../backend/agent/day_plan.py)):

1. Der User nennt einen Ort („in der Nähe von Belém“): Der Ort wird über die Adresssuche gefunden.
2. Der User sagt „beim Hotel“: die gespeicherte Unterkunft.
3. Der Tag hat schon Einträge mit Ort: der letzte Eintrag vor der gewünschten Uhrzeit. So findet „danach“ das Restaurant in der Nähe des Termins.
4. Sonst die Unterkunft, und wenn es keine gibt, die Mitte der Zielstadt.

Nennt der User keinen Tag, gilt der Tag der letzten Liste, sonst der Ankunftstag. Der Agent nennt den Tag in der Antwort, damit der User korrigieren kann. Ein Tag außerhalb des Aufenthalts wird nicht übernommen.

## Daten

**Tageseintrag (`DayItem`)** in [`backend/planning/models.py`](../backend/planning/models.py), Migration `0007_day_items`:

| Feld | Inhalt |
| --- | --- |
| `date` | Tag des Aufenthalts |
| `start`, `end` | Ortszeit; beide leer, wenn der User keine Uhrzeit genannt hat. Ohne Endzeit setzt der Agent 90 Minuten an. |
| `kind` | `appointment` (eigener Termin), `sight`, `restaurant` |
| `title` | Name des Orts oder Titel des Termins |
| `place` | der Ort, wie ihn der Places Service geliefert hat (Name, Koordinaten, Text, Bild, Öffnungszeiten, Links). Beim Termin der genannte Ort, falls er gefunden wurde. |

Derselbe Ort am selben Tag wird ersetzt und nicht doppelt eingetragen. Ändert sich das Reiseziel, werden die Einträge verworfen.

**Vorschlagsliste:** Jede Antwort mit einer Liste trägt sie als `suggestions` an der Nachricht (`Message.suggestions`): `{"kind", "date", "time", "near", "places"}`. „Nummer 2“ und der Klick beziehen sich immer auf die letzte Liste der Sitzung.

## Was das LLM liest

Neun zusätzliche Felder in `EXTRACTION_SCHEMA` ([`backend/agent/prompts.py`](../backend/agent/prompts.py), Prompt-Version `v8`). Sie gehören nicht zum Reise-State.

| Feld | Bedeutung | Beispiel |
| --- | --- | --- |
| `suggest_kind` | wofür der User Vorschläge möchte | `sights`, `restaurants` |
| `plan_date` | der Tag, um den es geht | `2026-12-14` |
| `plan_time`, `plan_end` | Uhrzeiten | `10:00`, `18:00` |
| `suggest_near` | Ort, in dessen Nähe gesucht wird | „Belém“, „Hotel“ |
| `suggest_cuisine` | Küche als englisches Wort | `italian` |
| `picked_place` | Nummer aus der letzten Liste | „das zweite“ → `2` |
| `appointment`, `appointment_place` | Titel und Ort eines eigenen Termins | „Konferenz“, „Kongresszentrum“ |

Zwei Regeln verhindern Verwechslungen:
- Ein Datum in einer solchen Nachricht ist ein Tag des Aufenthalts und kein neues Reisedatum. Es löst keine neue Flugsuche aus.
- Wurde gerade eine Liste von Orten gezeigt, meint eine bloße Zahl einen Ort (`picked_place`) und keine Flugverbindung (`selected_option`).

## Schnittstellen

- **`POST …/messages/`:** Die Antwort (`reply`) hat das neue Feld `suggestions` (sonst `null`). `fields` darf `picked_place` enthalten, die ID eines Orts aus der letzten Liste; eine unbekannte ID ergibt `400`.
- **`GET …/itinerary/`:** neues Feld `items`, die Tageseinträge nach Tag und Uhrzeit sortiert: `{"date", "start", "end", "kind", "title", "place"}`.
- **Journey Planner, `POST /place-search`:** `{"kind", "center": {"latitude", "longitude"}, "limit", "cuisine"}` → `{"status": "ok" | "no_results" | "error", "places": […], "error"}`. Intern, nur das Backend ruft ihn auf.

## Oberfläche

- **Chat:** Eine Liste erscheint als Karten mit Bild, Art oder Küche, Entfernung, Öffnungszeiten, Eintritt, Kurztext und Links zu Website und Wikipedia. Der Knopf **Add to day** übernimmt den Ort; danach steht dort „In your day“.
- **Plan:** Alle Tage des Aufenthalts sind wählbar, die Schlösser gibt es nur noch in der Vorschau vor der Wahl einer Verbindung. Einträge stehen nummeriert im Zeitstrahl des Tages: Sehenswürdigkeit türkis, Restaurant orange, eigener Termin grau. Ein leerer Tag sagt, was man den Assistenten fragen kann.
- **Karte:** zeigt den gewählten Tag. Eingetragene Orte tragen ihre Nummer aus dem Plan. Solange eine Liste die letzte Antwort ist, erscheinen ihre Orte als weiße Punkte mit der Nummer ihrer Karte.
- **Quellenangabe:** Unter jeder Liste steht „© OpenStreetMap contributors“ und der Hinweis auf Wikipedia. Das verlangen die Lizenzen.

## Einstellungen

| Variable | Wo | Standard | Bedeutung |
| --- | --- | --- | --- |
| `PLACES_PROVIDER` | Journey Planner | `dummy` (in Docker Compose `places-service`) | `dummy`: erfundene Orte ohne Netz. `places-service`: der Places Service. |
| `PLACES_SERVICE_URL` | Journey Planner | `http://localhost:8102` | Adresse des Places Service; Compose setzt `http://places-service:8000` |
| `PLACES_SOURCE` | Places Service | `live` | `sample`: erfundene Orte ohne Netz (CI-Stack) |

## Ausprobieren

```sh
docker compose up --build --wait
docker compose exec -T backend python manage.py migrate
```

Dann im Chat eine Verbindung wählen und zum Beispiel schreiben: „Was kann ich mir am zweiten Tag ansehen?“

Tests:

```sh
docker compose exec -T backend python manage.py test agent.test_day_plan --noinput
docker compose exec -T journey-planner python manage.py test planner.test_places --noinput
cd domain-services/services/places-service && python3 -m unittest
```

## Wo was im Code steht

| Teil | Datei |
| --- | --- |
| Places Service | `domain-services/services/places-service/` |
| Anbindung im Planner, `POST /place-search` | `journey-planner/planner/providers/place_search.py`, `views.py` |
| Schritte des Agenten | `backend/agent/day_plan.py`, Einbindung in `main_agent.py` (Schritt 3) |
| Deutsche Texte der Listen und Einträge | `backend/agent/texts.py` |
| Muster des Offline-Ersatzes | `backend/llm/offline.py` (`_day_plan`) |
| Tabelle und Speicherung | `backend/planning/models.py` (`DayItem`), `itinerary.py` |
| Karten im Chat | `frontend/src/features/chat/PlaceCards.tsx`, `placeText.ts` |
| Einträge im Plan und auf der Karte | `frontend/src/features/chat/route.ts`, `RoutePanel.tsx`, `RouteMap.tsx` |

## Bezug zu den Tickets

| Ticket | Was davon hier steckt |
| --- | --- |
| AG12-1 #137 Orts-Werkzeug | Places Service und `POST /place-search`, mit echten Daten statt Beispieldaten |
| AG12-2 #138 Vorschläge passend zu den Wünschen | Listen nach Tag, Ort, Uhrzeit und Küche; noch keine Auswahl nach Vorlieben |
| AG12-3 #139 Vorschlag in den Tagesplan übernehmen | `picked_place`, `DayItem` |
| AG11-2 #136 Nachrichten mit Tagesbezug | `plan_date`, Einträge je Tag |
| JP08 #108 Routen für einzelne Urlaubstage | noch offen: Wege zwischen den Einträgen |

Den Destination Agent hatte das Team gestrichen. Hier übernimmt der Main-Agent diese Aufgabe mit dem Places Service als Werkzeug. Ob der Places Service als Domain Service in `domain-services/` bleibt und einen Platz im Vertrag bekommt, ist mit Marvin zu klären.
