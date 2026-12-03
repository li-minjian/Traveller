# Tage planen: Termine, Sehenswürdigkeiten, Restaurants, Unterkunft

> **Stand:** zweite Version auf dem Testbranch `feature/experiment-places`. Sie baut auf [DOOR_TO_DOOR.md](DOOR_TO_DOOR.md) auf und ist wie diese noch nicht für `main` gedacht.

Sobald eine Verbindung gewählt ist, kann der User die Tage am Ziel füllen: eigene Termine eintragen, sich Sehenswürdigkeiten oder Restaurants zeigen lassen und einen Ort in einen Tag übernehmen. Die Wege zwischen den Einträgen plant der Agent selbst. Wer noch keine Unterkunft hat, lässt sich Hotels zeigen und wählt eines aus.

**Was geht:**
- Termine mit Uhrzeit und Ort
- Listen von Sehenswürdigkeiten und Restaurants rund um einen Ort, Übernahme per Klick oder im Chat
- Liste von Unterkünften (Hotels, Hostels, Pensionen, Apartments), Auswahl als Unterkunft der Reise
- Wege zwischen den Einträgen eines Tages: Unterkunft → erster Eintrag → nächster Eintrag → zurück
- Einträge über den Chat verschieben, streichen, einen Tag leeren oder anzeigen
- Nachrichten ohne Tag gelten für den Tag, der im Plan geöffnet ist

**Was noch nicht geht:** ein ganzer Tagesvorschlag („was wäre ein guter Plan?“), Preise für Unterkünfte, Eintrittspreise in der Kostenübersicht, Ändern per Klick im Plan (bewusst: Änderungen laufen über den Chat).

## Ablauf

| User | Was passiert | Plan und Karte |
| --- | --- | --- |
| „Ich habe noch keine Unterkunft. Zeig mir Hotels.“ | Sechs Hotels rund um die Stadtmitte als Karten: Sterne, Entfernung, Adresse, Website, Link „Check prices“. Keine Preise. | Punkte der Hotels auf der Karte |
| „Ich nehme das zweite“ oder Klick auf **Stay here** | Das Hotel wird die Unterkunft der Reise. Der Weg vom Flughafen dorthin und der Rückweg zum Flughafen werden geplant. | Anreisetag endet am Hotel |
| „Am 14.12. habe ich von 10 bis 18 Uhr eine Konferenz im Centro Cultural de Belém“ | Der Termin wird eingetragen, der Ort über die Adresssuche gefunden. Hin- und Rückweg vom Hotel werden geplant. | Tag 14.12.: Weg, Termin, Weg |
| „Welche Restaurants gibt es danach in der Nähe?“ | Sechs Restaurants rund um den Termin: Küche, Entfernung, Öffnungszeiten, Website. | Nummerierte Punkte auf der Karte |
| „Das zweite um 19 Uhr“ oder Klick auf **Add to day** | Das Restaurant steht von 19:00 bis 20:30 Uhr im Tag. Die Wege des Tages werden neu geplant. | Weg → Termin → Weg → Restaurant → Weg |
| „Verschieb das Restaurant auf 20 Uhr“ | Neue Uhrzeit, gleiche Dauer. Wege neu. | Plan aktualisiert |
| „Ich will den Tag noch mal überarbeiten“ | Der Agent zeigt den Tag nummeriert und sagt, wie man ändert. | – |
| „Streich Nummer 2“ / „Mach den Tag leer“ | Der Eintrag oder der ganze Tag wird entfernt. | Plan aktualisiert |

## Wer macht was

```
Frontend ──► Backend (Main-Agent) ──► Journey Planner ──► Places Service ──► Photon, OpenStreetMap,
                    │                   POST /place-search                     Wikidata, Wikipedia
                    │                   POST /local-route  ──► Transitous (Fahrplan und Fußwege)
                    │                   POST /geocode      ──► Photon (Adresssuche)
                    └──► LLM (liest die Nachricht, schreibt einen Satz)
```

- **Der Code entscheidet**, was gesucht wird, wo und für welchen Tag, welche Wege geplant werden, und schreibt jeden Namen, jede Uhrzeit und jede Entfernung in die Antwort.
- **Das LLM liest** nur, was der User will, und schreibt einen Satz drumherum. Es erfindet keine Orte, Zeiten oder Preise.
- **Keine Bewertungen, keine Zimmerpreise:** Die Quellen kennen beides nicht. Der Agent nennt deshalb keinen Ort „gut“, „verfügbar“ oder „am besten“ und nennt nie einen Preis pro Nacht.

Alle Aufrufe sind normale HTTP-Anfragen mit JSON (REST). Es läuft nichts über MCP; siehe [Warum über den Journey Planner?](#warum-über-den-journey-planner).

## Unterkunft suchen

Der Agent fragt nach der Unterkunft und bietet die Suche gleich mit an („schreib ‚Unterkunft suchen‘“).

- **Welche Art:** Ohne Wunsch zeigt die Liste **Hotels**. In einer Innenstadt wären die nächsten Unterkünfte aller Arten fast nur Hostels. „Lieber Hostels“, „Pensionen“, „Ferienwohnungen“ oder „alle Unterkünfte“ ändert das.
- **Wo:** in der Nähe des genannten Orts („Hotels in Alfama“), sonst rund um die Stadtmitte. Sortiert nach Entfernung.
- **Was die Karte zeigt:** Art, Sterne (bei etwa einem Fünftel eingetragen), Entfernung, Adresse, Telefon, Website.
- **Preise:** gibt es in diesen Daten nicht. Jede Karte hat den Link **Check prices**. Er öffnet die Suche von Booking.com mit Name, Stadt, den Nächten der Reise und der Zahl der Reisenden. Ob die Unterkunft dort gelistet ist, wissen wir nicht. Gebucht wird nichts aus Traveller heraus.
- **Auswahl:** „Nummer 2“ oder Klick. Die Unterkunft wird mit ihren Koordinaten übernommen (keine neue Adresssuche), und die beiden Wege zum und vom Flughafen werden geplant. Sind schon Tage geplant, werden deren Wege an die neue Unterkunft angepasst.

Eine Adresse oder ein Hotelname im Chat geht weiterhin, ohne Suche.

Warum keine Preise: Die Hotel-Schnittstelle von Travelpayouts (Hotellook) wurde im Oktober 2025 abgeschaltet. Andere Quellen mit Preisen brauchen einen Partnervertrag oder ein Konto mit Zahlungsmittel.

## Wege am Tag

Für jeden Tag bildet der Code eine Kette aus den **Einträgen in der Reihenfolge der Uhrzeit** ([`backend/agent/day_ways.py`](../backend/agent/day_ways.py)). Die Unterkunft steht nur dann am Anfang oder am Ende der Kette, wenn der Nutzer das gesagt oder angeklickt hat:

| | Anfang des Tags | Ende des Tags |
| --- | --- | --- |
| Ankunftstag | Unterkunft (dort kommt der Weg vom Flughafen an) | offen |
| Tage dazwischen | offen | offen |
| Tag des Rückflugs | offen | Unterkunft (dort startet der Weg zum Flughafen) |

„Offen“ heißt: Es wird kein Weg von oder zur Unterkunft geplant, und der Plan zeigt einen Hinweis. Der Nutzer legt es fest mit „Ich gehe vom Hotel aus hin“, „Danach zurück ins Hotel“ oder per Klick (`fields.day_ends`); mit „Am 15. starte ich doch woanders“ nimmt er es zurück. Gespeichert wird es je Tag in `PlanningSession.day_ends`.

- Ein Weg kommt pünktlich zum nächsten Eintrag an. Der letzte Weg startet, wenn der letzte Eintrag endet.
- Der Journey Planner entscheidet zwischen **zu Fuß** und **Nahverkehr** (`POST /local-route` mit `mode: "auto"`): Bis 20 Minuten wird gelaufen. Bei längeren Strecken gewinnt der Nahverkehr nur, wenn er mehr als 5 Minuten spart.
- Einträge **ohne Uhrzeit oder ohne Ort** stehen nicht in der Kette. Die Antwort nennt sie.
- Ohne bekannte Unterkunft gibt es nur die Wege zwischen den Einträgen.
- Liegt ein Eintrag höchstens 60 m von der Unterkunft entfernt, gibt es dorthin keinen Weg. Die Antwort sagt das: „Ohne Weg: ‚Desi Massala‘ liegt direkt bei deiner Unterkunft.“
- Müsste ein Weg starten, bevor der Eintrag davor endet, wird er trotzdem geplant und mit **Achtung** markiert. Der User entscheidet, was weicht.
- Die Wege werden neu geplant, wenn sich die Einträge des Tages oder die Unterkunft ändern. Antwortet der Planner nicht, wird es mit der nächsten Nachricht erneut versucht.
- Wege zu Fuß kosten nichts; für Bus und Bahn gibt es keine Preise.

Zwei Schutzregeln:
- **Ort in der Nähe:** Ein Ort für einen Tag darf höchstens 80 km vom Ziel entfernt liegen. Sonst ist es ein falscher Treffer der Adresssuche (ein Café gleichen Namens in einer anderen Stadt). Der Termin wird dann ohne Ort gespeichert, und der Agent fragt nach der Adresse.
- **Flugzeiten:** Liegt ein Eintrag vor der Ankunft am ersten Tag oder nach der Abfahrt zum Flughafen am letzten Tag, wird er gespeichert und mit einer Warnung versehen.

## Ändern über den Chat

Einträge mit Uhrzeit ändert der User über den Chat. Knöpfe gibt es im Plan nur für offene Ideen (Uhrzeit setzen, entfernen) und für die Hinweise, siehe [Oberfläche](#oberfläche).

| Nachricht | Wirkung |
| --- | --- |
| „Streich das Restaurant“, „Lösch das Castelo“, „Streich Nummer 2“ | ein Eintrag wird entfernt |
| „Verschieb das Museum auf 15 Uhr“ | neue Uhrzeit, die Dauer bleibt |
| „Verschieb das Restaurant auf den 16.12.“ | anderer Tag, Uhrzeit bleibt |
| „Mach den 15.12. wieder leer“ | alle Einträge des Tages werden entfernt |
| „Zeig mir den 15.12.“, „Ich will den Tag überarbeiten“ | der Tag wird nummeriert angezeigt |

Wie der Eintrag gefunden wird: über seinen Namen oder einen Teil davon (auch ohne Akzente), über seine Art („das Restaurant“, „der Termin“) oder über seine Nummer am Tag. Passen mehrere, entscheidet der geöffnete Tag; sonst fragt der Agent nach. Passt keiner, sagt er das.

## Nachfrage nach der Uhrzeit

Wird ein Ort ohne Uhrzeit übernommen, fragt der Agent: „Um wie viel Uhr möchtest du bei ‚Residenz München‘ sein?“ Die nächste Nachricht darf nur aus der Uhrzeit bestehen („10 Uhr“, „um 14:30“, „von 10 bis 13 Uhr“).

- **Welcher Eintrag gemeint ist**, merkt sich der Code für genau eine Nachricht (`PlanningSession.awaiting_time`). Dem LLM wird dafür `Asked field: plan_time` mitgegeben.
- **Mehrere Einträge ohne Uhrzeit:** Die Antwort gilt dem Eintrag, nach dem gefragt wurde. Danach fragt der Agent nach dem nächsten.
- **Eine Uhrzeit ohne offene Frage** wird nicht gespeichert. Der Agent sagt das und fragt, wofür sie gedacht ist.
- **Keine falschen Bestätigungen:** Das LLM darf nur bestätigen, was der Code als erledigt meldet. Hat eine Nachricht nichts geändert, steht das ausdrücklich in seiner Anweisung.

- **Keine Antwort ist auch in Ordnung.** „Weiß ich noch nicht“ oder eine Nachricht zu etwas anderem: Der Eintrag bleibt als **offene Idee** am Tag stehen. Die Uhrzeit lässt sich später im Plan wählen oder im Chat sagen.

Tests: `backend/agent/test_day_time.py`. Jeder Test spielt Frage und Antwort.

## Welcher Tag gemeint ist

1. Der Tag, den die Nachricht nennt („am 15.12.“).
2. Bei einer Auswahl aus einer Liste: der Tag dieser Liste.
3. Der Tag, um den es in der letzten Antwort ging (`PlanningSession.talk_day`). Er gilt für genau die nächste Nachricht. Zeigt der Agent den Montag und der User schreibt „streich Nummer 2“, ist der Montag gemeint, auch wenn im Plan der Dienstag offen ist.
4. Der Tag, der im Plan geöffnet ist. Das Frontend schickt ihn mit jeder Nachricht als `fields.selected_day`.
5. Bei Listen ohne das alles: der Ankunftstag.

Der Agent nennt den Tag in der Antwort. Ein Tag außerhalb des Aufenthalts wird nicht übernommen.

## Wo gesucht wird

Für Sehenswürdigkeiten und Restaurants, in dieser Reihenfolge (`_center` in [`backend/agent/day_plan.py`](../backend/agent/day_plan.py)):

1. Der User nennt einen Ort. Ist es ein Eintrag aus dem Plan („in der Nähe vom Castelo“), gilt dessen Ort. Sonst wird er über die Adresssuche gefunden.
2. Der User sagt „beim Hotel“: die gespeicherte Unterkunft.
3. Der Tag hat schon Einträge mit Ort: der letzte Eintrag vor der gewünschten Uhrzeit. So findet „danach“ das Restaurant in der Nähe des Termins.
4. Sonst die Unterkunft, und wenn es keine gibt, die Mitte der Zielstadt.

## Daten

**Tageseintrag (`DayItem`)** in [`backend/planning/models.py`](../backend/planning/models.py):

| Feld | Inhalt |
| --- | --- |
| `date` | Tag des Aufenthalts |
| `start`, `end` | Ortszeit; beide leer, wenn der User keine Uhrzeit genannt hat. Ohne Endzeit setzt der Agent 90 Minuten an. |
| `kind` | `appointment` (eigener Termin), `sight`, `restaurant` |
| `title` | Name des Orts oder Titel des Termins |
| `place` | der Ort, wie ihn der Places Service geliefert hat. Beim Termin der genannte Ort, falls er gefunden wurde. |

Derselbe Ort am selben Tag wird ersetzt und nicht doppelt eingetragen. Ändert sich das Reiseziel, werden die Einträge verworfen.

**Wege am Tag** stehen als JSON an der Sitzung (`PlanningSession.day_ways`): je Datum eine Liste von Wegen. Ein Weg ist aufgebaut wie ein Weg zum Flughafen (Abschnitte, Zeiten, Linie für die Karte) und hat zusätzlich `date`, `position` (zu welchem Eintrag des Tages er führt; `null` = zurück zur Unterkunft), `from`, `to` und `conflict_minutes`.

**Unterkunft aus der Liste:** `Place.info` (JSON) hält, was der Places Service über sie weiß: `id`, `name`, `category`, `stars`, `website`, `phone`, `address`, `price_url`. Bei einer getippten Adresse ist `info` leer.

**Vorschlagsliste:** Jede Antwort mit einer Liste trägt sie als `suggestions` an der Nachricht: `{"kind", "date", "time", "near", "places", "category"}`. `kind` ist `sights`, `restaurants` oder `accommodation`; bei Unterkünften ist `date` `null`. „Nummer 2“ und der Klick beziehen sich immer auf die letzte Liste der Sitzung.

Migrationen: `0007_day_items`, `0008_return_ways_day_ways`.

## Was das LLM liest

Zusätzliche Felder in `EXTRACTION_SCHEMA` ([`backend/agent/prompts.py`](../backend/agent/prompts.py), Prompt-Version `v9`). Sie gehören nicht zum Reise-State.

| Feld | Bedeutung | Beispiel |
| --- | --- | --- |
| `suggest_kind` | wofür der User Vorschläge möchte | `sights`, `restaurants`, `accommodation` |
| `stay_type` | Art der Unterkunft | `hotel`, `hostel`, `guest_house`, `apartment`, `any` |
| `plan_date` | der Tag, um den es geht | `2026-12-14` |
| `plan_time`, `plan_end` | Uhrzeiten | `10:00`, `18:00` |
| `suggest_near` | Ort, in dessen Nähe gesucht wird | „Belém“, „Hotel“ |
| `suggest_cuisine` | Küche als englisches Wort | `italian` |
| `picked_place` | Nummer aus der letzten Liste | „das zweite“ → `2` |
| `appointment`, `appointment_place` | Titel und Ort eines eigenen Termins | „Konferenz“, „Kongresszentrum“ |
| `edit_action` | Änderung am Plan | `remove`, `move`, `clear_day`, `show_day` |
| `edit_target` | der gemeinte Eintrag | „Castelo de São Jorge“, „2“ |
| `move_to_date` | neuer Tag beim Verschieben | `2026-12-16` |

Das LLM bekommt dafür zwei Zeilen Kontext: **Day entries** (die Einträge mit Datum, Uhrzeit, Titel und Art) und **Day in focus** (der geöffnete Tag). So kann es „das Restaurant“ dem genauen Titel zuordnen.

Regeln gegen Verwechslungen:
- Ein Datum in einer solchen Nachricht ist ein Tag des Aufenthalts und kein neues Reisedatum.
- Wurde gerade eine Liste gezeigt, meint eine bloße Zahl einen Ort der Liste und keine Flugverbindung.
- „Unterkunft suchen“ ist keine Adresse.
- Eine Änderung („streich das Restaurant“) startet keine neue Suche nach Restaurants.

## Schnittstellen

- **`POST …/messages/`**
  - `fields.picked_place`: ID eines Orts aus der letzten Liste; unbekannte ID → `400`.
  - `fields.selected_day`: der im Plan geöffnete Tag, `YYYY-MM-DD`; kein Datum → `400`. Kein Feld des Reise-States.
  - `fields.day_ends`: `{"date": "2026-12-15", "start": "stay"}` oder `"end"`, Werte `stay` (Unterkunft) und `open`. Legt fest, wo der Tag beginnt oder endet.
  - `fields.entry`: `{"date", "title", "start": "10:00", "end"?}` setzt die Uhrzeit eines Eintrags; `{"date", "title", "remove": true}` entfernt ihn.
  - `day_ends` und `entry` sind **Klicks**: je Nachricht nur einer, ohne Text (sonst `400`). Das Backend speichert dazu eine Nachricht des Nutzers in Worten, zum Beispiel „Am Dienstag, 15.12. starte ich an der Unterkunft.“
  - Die Antwort (`reply`) hat das Feld `suggestions` (sonst `null`).
  - Führt das LLM das Gespräch, sucht es selbst über Werkzeuge; die Liste kann dann ohne Tag kommen (`date: null`) und nennt Suchradius und Fortsetzung. Siehe [CONVERSATION.md](CONVERSATION.md).
- **`GET …/itinerary/`**
  - `items`: die Tageseinträge nach Tag und Uhrzeit.
  - `day_ways`: `{"2026-12-14": [Weg, …]}`; Tage ohne Wege fehlen.
  - `day_ends`: `{"2026-12-15": {"start": "open", "end": "stay"}}` für jeden Tag mit Einträgen: was für den Tag gerade gilt.
  - `way_choices`: alle Wege zum und vom Flughafen, für die es mehr als eine Möglichkeit gibt, mit dem aktuellen Stand (`chosen`). Aufbau wie `reply.choices`, siehe [CONVERSATION.md](CONVERSATION.md#wege-als-fragen-zum-anklicken).
  - `places.accommodation.info`: siehe oben.
  - `routes` und `options` kennen zusätzlich `return_access` und `return_egress`, siehe [DOOR_TO_DOOR.md](DOOR_TO_DOOR.md#rückreise).
- **Journey Planner, intern**
  - `POST /place-search`: `{"kind": "sights" | "restaurants" | "accommodation", "center", "limit", "cuisine", "category"}` → `{"status", "places", "error"}`.
  - `POST /local-route` mit `"mode": "auto"` oder `"walk"`: ein Weg, keine Auswahl.

## Warum über den Journey Planner?

Der Main-Agent fragt die Services nie direkt. Alles läuft über den Journey Planner:

- **Eine Tür für alle Daten.** Der Agent kennt eine Adresse und ein Format. Welcher Service dahinter steht (Flight Service, Places Service, Transitous, Photon), kann wechseln, ohne dass der Agent sich ändert.
- **Austauschbar für Tests.** Im Planner lässt sich jede Quelle auf erfundene Daten stellen (`dummy`, `estimate`, `sample`). So laufen Tests und der CI-Stack ohne Netz.
- **Kein LLM, keine Datenbank.** Der Planner rechnet und fragt ab. Fehler einer Quelle werden dort zu einer klaren Antwort (`error`), statt den Chat zu brechen.
- **Der Code ruft auf, nicht das LLM.** Das LLM entscheidet nicht selbst, wann welcher Service gefragt wird. Es liest die Nachricht in ein festes Schema; der Code entscheidet danach. Deshalb gibt es kein MCP und kein „Tool Calling“: Beides wäre dafür da, dass das Modell selbst Werkzeuge wählt.

Ob das Suchen von Orten auf Dauer über den Planner laufen soll, ist offen. Fachlich ist es keine Reiseplanung. Für den Versuch hält es die Architektur einfach: ein Weg vom Agenten zu den Daten.

## Oberfläche

- **Chat:** Listen erscheinen als Karten. Bei Unterkünften: Art, Sterne, Entfernung, Adresse, Telefon, Website, **Check prices**, Knopf **Stay here**. Änderungen am Tag erscheinen als Blöcke „Eingetragen“, „Verschoben“, „Gestrichen“ und „Wege am …“; Warnungen mit Warnzeichen.
- **Plan:** Im Zeitstrahl stehen Wege (gelb) zwischen den Einträgen: Sehenswürdigkeit türkis, Restaurant orange, eigener Termin grau. Ein Weg mit Zeitkonflikt hat einen Warnhinweis. Die gewählte Unterkunft zeigt Sterne, Adresse und Links.
- **Hinweise im Zeitstrahl:** Was noch fehlt, steht als blauer Punkt mit Info-Zeichen an der Stelle, an die es gehört, mit Knöpfen für die Antwort:
  - über dem Flug: „The way to the airport is not planned yet“ mit **Enter my address** (setzt den Cursor ins Eingabefeld),
  - nach dem Flug: „Where you stay is still open“ mit **Enter my address** und **Suggest places to stay**,
  - an einem leeren Tag: „Nothing planned for this day yet“ mit **Suggest sights** und **Suggest restaurants**,
  - vor dem ersten Eintrag: „How you get to … is open“ mit **From my accommodation** und **Somewhere else**,
  - nach dem letzten Eintrag: „What comes after … is open“ mit **Back to my accommodation** und **Restaurants nearby**.
  - Ein Eintrag mit Uhrzeit, aber ohne bekannten Ort, trägt die Warnung, dass kein Weg zu ihm geplant ist.
- **Offene Ideen:** Einträge ohne Uhrzeit stehen nicht im Zeitstrahl, sondern darunter als Karten („Open ideas for this day“), mit Buchstaben A, B, … in Blau. Jede Karte hat ein Feld für die Uhrzeit, **Add to the day** und einen Knopf zum Entfernen. Der Klick geht als `fields.entry` an den Agenten, steht als Satz im Chat, und der Agent plant die Wege des Tags neu.
- **Karte:** zeigt den gewählten Tag mit den Linien der Wege. Fußwege sind gepunktet. Offene Ideen haben blaue Stecknadeln mit ihrem Buchstaben, ohne Linie.

## Einstellungen

| Variable | Wo | Standard | Bedeutung |
| --- | --- | --- | --- |
| `PLACES_PROVIDER` | Journey Planner | `dummy` (in Docker Compose `places-service`) | `dummy`: erfundene Orte ohne Netz. `places-service`: der Places Service. |
| `PLACES_SERVICE_URL` | Journey Planner | `http://localhost:8102` | Adresse des Places Service; Compose setzt `http://places-service:8000` |
| `PLACES_SOURCE` | Places Service | `live` | `sample`: erfundene Orte ohne Netz (CI-Stack) |
| `LOCAL_ROUTES` | Journey Planner | siehe [DOOR_TO_DOOR.md](DOOR_TO_DOOR.md) | `transitous` oder `estimate`; gilt auch für die Wege am Tag |

## Ausprobieren

```sh
docker compose up --build --wait
docker compose exec -T backend python manage.py migrate
```

Dann im Chat eine Verbindung wählen und zum Beispiel schreiben: „Unterkunft suchen“, „Was kann ich mir am zweiten Tag ansehen?“, „Streich das Museum“.

Tests:

```sh
docker compose exec -T backend python manage.py test agent.test_day_plan agent.test_day_ways agent.test_day_edit agent.test_stay_search --noinput
docker compose exec -T journey-planner python manage.py test planner.test_places planner.test_local --noinput
cd domain-services/services/places-service && python3 -m unittest
```

## Wo was im Code steht

| Teil | Datei |
| --- | --- |
| Places Service | `domain-services/services/places-service/` |
| Anbindung im Planner, `POST /place-search` | `journey-planner/planner/providers/place_search.py`, `views.py` |
| Fußwege und „zu Fuß oder Nahverkehr“ | `journey-planner/planner/providers/local_routes.py` (`_short_way`) |
| Termine, Listen, Auswahl, Ändern, Unterkunftssuche | `backend/agent/day_plan.py` |
| Wege am Tag | `backend/agent/day_ways.py` |
| Einbindung in den Agenten | `backend/agent/main_agent.py` (Schritt 3) |
| Deutsche Texte | `backend/agent/texts.py` |
| Link zum Preise-Prüfen | `backend/agent/local_info.py` (`price_check_url`) |
| Muster des Offline-Ersatzes | `backend/llm/offline.py` (`_day_plan`) |
| Tabellen und Speicherung | `backend/planning/models.py`, `itinerary.py` |
| Karten im Chat | `frontend/src/features/chat/PlaceCards.tsx`, `placeText.ts` |
| Einträge und Wege im Plan und auf der Karte | `frontend/src/features/chat/route.ts`, `RoutePanel.tsx`, `RouteMap.tsx` |

## Bekannte Grenzen

- **Keine Preise für Unterkünfte**, keine freien Zimmer, keine Bewertungen.
- **Nur die nächsten 50 Orte** je Anfrage: ein Umkreis, kein Überblick über die ganze Stadt.
- **Eine Auswahl je Nachricht:** „Nummer 1 um 10 Uhr und Nummer 3 um 14 Uhr“ übernimmt nur einen Ort.
- **Wege am Tag nur zu Fuß oder mit Nahverkehr.** Ein Taxi lässt sich dafür nicht wählen.
- **Ein Eintrag nach dem Rückflug** bekommt am Tag des Rückflugs trotzdem den Weg zur Unterkunft; er trägt eine Warnung.
- **Öffnungszeiten werden nicht geprüft.** Sie stehen am Ort, aber der Agent warnt nicht, wenn ein Museum an dem Tag geschlossen ist.
- **Antwortzeit:** Eine Nachricht braucht mit echtem LLM und echten Daten etwa 8 bis 15 Sekunden.

## Bezug zu den Tickets

| Ticket | Was davon hier steckt |
| --- | --- |
| AG12-1 #137 Orts-Werkzeug | Places Service und `POST /place-search`, mit echten Daten statt Beispieldaten |
| AG12-2 #138 Vorschläge passend zu den Wünschen | Listen nach Tag, Ort, Uhrzeit, Küche und Art der Unterkunft; noch keine Auswahl nach Vorlieben |
| AG12-3 #139 Vorschlag in den Tagesplan übernehmen | `picked_place`, `DayItem` |
| AG11-2 #136 Nachrichten mit Tagesbezug | `plan_date`, `selected_day`, Ändern über den Chat |
| JP08-1 #125 Weg vor Ort im Planner | `mode: "auto"` und `"walk"` in `POST /local-route` |
| JP08-2 #126 Wegfrage im Chat und Eintrag im Reiseplan | Wege am Tag, automatisch statt auf Nachfrage |
| DS11 #94, JP07 #100 Unterkunft | Liste und Auswahl ohne Preise; kein eigener Accommodation-Service, kein Budget |

Den Destination Agent hatte das Team gestrichen. Hier übernimmt der Main-Agent diese Aufgabe mit dem Places Service als Werkzeug. Ob der Places Service als Domain Service in `domain-services/` bleibt und einen Platz im Vertrag bekommt, ist mit Marvin zu klären.
