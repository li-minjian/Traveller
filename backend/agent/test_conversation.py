"""Tests for the turns the LLM leads (agent/conversation.py) and for its tools.

No real LLM and no tool server: a FakeLLM plays the model, call by call, and
a fake tool box plays the MCP server. The trip is set up with the rule-based
OfflineLLM, which cannot call tools; then single turns run with the fake.
"""

import io
import json
import urllib.error
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from agent import conversation, texts
from agent.test_day_ways import HOME, HOTEL, STAYS, Conversation
from agent.tests import example, extraction
from agent.toolbox import McpToolBox, ToolError
from llm import FakeLLM, LLMUnavailable, Message, Tool
from llm.base import ToolCall
from llm.gemini import GeminiClient

ALFAMA = {"label": "Alfama, Lisboa", "latitude": 38.7118, "longitude": -9.13}
_ARRIVAL = example("response_round_trip.json")["journeys"][0]["legs"][-1]["destination_stop"]["coordinates"]
#: The airport at the destination of the example trip, as the itinerary knows it.
AIRPORT = {"latitude": _ARRIVAL["latitude"], "longitude": _ARRIVAL["longitude"]}
SIGHT = {"id": "osm-W102", "kind": "sight", "name": "Castelo de São Jorge", "category": "attraction",
         "coordinates": {"latitude": 38.7139, "longitude": -9.1335}, "distance_m": 500, "sources": ["openstreetmap"]}
SEARCH_TOOL = Tool("search_places", "Places around a point.", {
    "type": "object", "properties": {"kind": {"type": "string"}, "latitude": {"type": "number"}},
})
FIND_TOOL = Tool("find_location", "Coordinates of a place.", {"type": "object", "properties": {}})


class FakeToolBox:
    """Plays the MCP server: fixed tools, fixed answers, every call recorded."""

    def __init__(self):
        self.calls = []
        self.down = False
        self.places = {"accommodation": STAYS, "sights": [SIGHT], "restaurants": []}

    def tools(self):
        if self.down:
            raise ToolError("down")
        return [SEARCH_TOOL, FIND_TOOL]

    def call(self, name, args):
        self.calls.append((name, dict(args)))
        if self.down:
            raise ToolError("down")
        if name == "find_location":
            return {"status": "ok", "results": [dict(ALFAMA)]}
        places = [dict(place) for place in self.places[args["kind"]]]
        return {
            "status": "ok" if places else "no_results", "places": places, "total": 14, "radius_km": 1.5,
            "offset": args.get("offset", 0), "has_more": True,
            "query": {name: value for name, value in args.items() if name != "limit"},
            "notes": "No ratings, no prices.",
        }

    def searches(self):
        return [args for name, args in self.calls if name == "search_places"]


def search(**args):
    return {"tool_calls": [{"name": "search_places", "args": args}]}


def answer(intro, closing="", ask=None):
    return intro + (f"\n---\n{closing}" if closing or ask else "") + (f"\nASK: {ask}" if ask else "")


@override_settings(LLM_PROVIDER="offline", MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="auto")
class LedByTheLlmTests(Conversation):
    """Single turns through the chat endpoint, with the fake model and the fake tools."""

    with_hotel = False

    def setUp(self):
        super().setUp()
        self.box = FakeToolBox()
        patcher = patch("agent.main_agent.McpToolBox", return_value=self.box)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("agent.main_agent.logger", "agent.conversation.logger"):
            quiet = patch(name)
            self.log = quiet.start()
            self.addCleanup(quiet.stop)

    def turn(self, text, *responses, **fields):
        """One message answered by the fake model; returns (reply, the fake)."""
        llm = FakeLLM(list(responses), tools=True)
        with patch("planning.views.get_llm_client", return_value=llm):
            response = self.post(text, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["reply"], llm

    def situation(self, llm, call=1):
        system = llm.calls[call]["system"]
        return json.loads(system.split("Situation: ", 1)[1])

    # -- who leads -------------------------------------------------------------

    def test_the_llm_writes_the_sentence_and_the_question_around_the_facts_of_the_code(self):
        reply, llm = self.turn(
            HOME,
            extraction(home_address="Florastraße 10, Pankow"),
            answer("Dein Startpunkt ist eingetragen.", "Hast du schon eine Unterkunft, oder soll ich suchen?", "accommodation"),
        )
        lines = reply["content"].split("\n")
        self.assertEqual(lines[0], "Dein Startpunkt ist eingetragen.")
        # The facts in between are the code's, unchanged.
        self.assertIn("Start: Florastraße 10, 13187 Berlin", lines)
        self.assertIn("Zum Flughafen gibt es diese Möglichkeiten:", lines)
        # A small heading sets the question apart, and the fixed question of the code is gone.
        self.assertEqual(lines[-2:], ["— Unterkunft —", "Hast du schon eine Unterkunft, oder soll ich suchen?"])
        self.assertNotIn("Wo übernachtest du in Lissabon?", reply["content"])
        # The ways are still offered as clickable choices.
        self.assertEqual([choice["kind"] for choice in reply["choices"]], ["access", "return_egress"])
        # Two model calls: reading the message, then leading the turn with the tools on offer.
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(llm.calls[1]["tools"], ["search_places", "find_location", "note_topic"])
        self.session.refresh_from_db()
        self.assertEqual(self.session.asked_topic, "accommodation")

    def test_the_heading_is_not_repeated_while_the_conversation_stays_with_one_part(self):
        ask = answer("Dein Startpunkt ist eingetragen.", "Hast du schon eine Unterkunft?", "accommodation")
        first, _ = self.turn(HOME, extraction(home_address="Florastraße 10, Pankow"), ask)
        self.assertIn("— Unterkunft —", first["content"])
        # The user changes a way; the agent comes back to the same question: no second heading.
        again, _ = self.turn(
            "Zum Flughafen lieber mit dem Taxi", extraction(access_mode="taxi"),
            answer("Das Taxi ist eingeplant.", "Und wo kommst du unter?", "accommodation"),
        )
        self.assertIn("Weg zum Flughafen (Taxi)", again["content"])
        self.assertNotIn("— Unterkunft —", again["content"])
        self.assertEqual(again["content"].split("\n")[-1], "Und wo kommst du unter?")
        # Another part of the trip gets its heading again.
        other, _ = self.turn(
            "Doch lieber mit der Bahn zum Flughafen", extraction(access_mode="transit"),
            answer("Die Bahn ist wieder eingeplant.", "Magst du schon etwas für deine Tage planen?", "day"),
        )
        self.assertEqual(other["content"].split("\n")[-2:], ["— Deine Tage —", "Magst du schon etwas für deine Tage planen?"])

    def test_what_the_llm_is_told_about_the_situation(self):
        _, llm = self.turn(HOME, extraction(home_address="Florastraße 10, Pankow"), answer("Ok."))
        situation = self.situation(llm)
        self.assertEqual(situation["trip"]["to"], "Lissabon")
        self.assertEqual(situation["start_address"], "Florastraße 10, 13187 Berlin")
        self.assertIsNone(situation["accommodation"])
        self.assertEqual([day["date"] for day in situation["days_of_the_stay"]][:2], ["2027-05-20", "2027-05-21"])
        self.assertIn("arrival day", situation["days_of_the_stay"][0]["note"])
        self.assertIn("flight home", situation["days_of_the_stay"][-1]["note"])
        # Where the user stays comes first; the start address is known, so it is no open point.
        self.assertEqual([point["topic"] for point in situation["open_points"]], ["accommodation", "day_plans"])
        self.assertEqual(situation["this_turn"]["done_by_the_code"], ["home", "way: access", "way: return_egress"])
        self.assertTrue(situation["this_turn"]["facts_are_shown_below_your_first_part"])
        # The airport at the destination is a point a search may be centred on.
        self.assertIn("Aeroporto de Lisboa", situation["known_points"][0]["name"])

    def test_the_next_message_is_read_against_the_question_the_llm_asked(self):
        self.turn(HOME, extraction(home_address="Florastraße 10, Pankow"),
                  answer("Ok.", "Wo übernachtest du?", "accommodation"))
        _, llm = self.turn("Hotel Avenida", extraction(accommodation_address="Hotel Avenida"), answer("Ok."))
        self.assertIn("Asked field: accommodation_address", llm.calls[0]["system"])
        # One turn later nothing is asked any more.
        _, llm = self.turn("Danke", extraction(intent="smalltalk"), answer("Gern."))
        self.assertIn("Asked field: none", llm.calls[0]["system"])

    def test_nothing_done_and_no_question_is_a_plain_answer(self):
        reply, _ = self.turn("Danke, das war es", extraction(intent="smalltalk"), answer("Gern, viel Spaß!"))
        self.assertEqual(reply["content"], "Gern, viel Spaß!")
        self.session.refresh_from_db()
        self.assertEqual(self.session.asked_topic, "")

    # -- searching with tools ---------------------------------------------------

    def test_a_search_for_a_place_to_stay_runs_through_the_tools(self):
        reply, llm = self.turn(
            "Ich suche noch ein Hotel in Alfama",
            extraction(suggest_kind="accommodation", suggest_near="Alfama", stay_type="hotel"),
            {"tool_calls": [{"name": "find_location", "args": {"query": "Alfama"}}]},
            search(kind="accommodation", latitude=38.7118, longitude=-9.13, category="hotel", limit=3),
            answer("Ich habe Hotels in Alfama gesucht.", "Welches gefällt dir?", "pick"),
        )
        # The address search is asked for the destination city, the place search with six places.
        self.assertEqual(self.box.calls[0], ("find_location", {"query": "Alfama", "near": "Lissabon"}))
        self.assertEqual(self.box.searches(), [
            {"kind": "accommodation", "latitude": 38.7118, "longitude": -9.13, "category": "hotel", "limit": 6},
        ])
        # The code did not search on its own: the planner was not asked for places.
        self.assertEqual(self.planner.place_searches, [])
        suggestions = reply["suggestions"]
        self.assertEqual((suggestions["kind"], suggestions["date"], suggestions["category"]), ("accommodation", None, "hotel"))
        self.assertEqual(suggestions["near"], {"latitude": 38.7118, "longitude": -9.13, "label": "Alfama, Lisboa"})
        self.assertEqual([place["id"] for place in suggestions["places"]], ["osm-N301", "osm-N303"])
        self.assertEqual((suggestions["offset"], suggestions["total"], suggestions["has_more"]), (0, 14, True))
        # The area that was searched, for the circle on the map.
        self.assertEqual(suggestions["radius_km"], 1.5)
        # The link to look up prices is added by the code, for the nights of the trip.
        self.assertIn("checkin=2027-05-20", suggestions["places"][0]["price_url"])
        lines = reply["content"].split("\n")
        self.assertEqual(lines[0], "Ich habe Hotels in Alfama gesucht.")
        self.assertIn("Hotels in der Nähe von Alfama, Lisboa:", lines)
        self.assertIn("1. Hotel do Chiado · Hotel · 4 Sterne · 210 m · Rua Nova do Almada 114, Lisboa", lines)
        # A question about the list right above it needs no heading.
        self.assertEqual(lines[-1], "Welches gefällt dir?")
        self.assertFalse([line for line in lines if line.startswith("—")])
        # The model saw names and stars, not addresses, phone numbers or links.
        shown = llm.calls[-1]["tool_results"][-1]["result"]["shown_to_the_user_as_cards"]
        self.assertEqual(shown[0], {"number": 1, "name": "Hotel do Chiado", "category": "hotel", "stars": 4.0, "distance_m": 210})

    def test_a_pick_from_that_list_is_still_the_work_of_the_code(self):
        self.turn("Hotel suchen", extraction(suggest_kind="accommodation"),
                  search(kind="accommodation", **AIRPORT),
                  answer("Hier sind Hotels.", "Welches?", "pick"))
        reply, llm = self.turn("das erste", extraction(picked_place=1),
                               answer("Deine Unterkunft ist eingetragen.", "Sollen wir Tage planen?"))
        self.assertIn("Asked field: picked_place", llm.calls[0]["system"])
        self.assertIn("Unterkunft: Hotel do Chiado, Rua Nova do Almada 114, Lisboa", reply["content"])
        self.assertEqual(self.plan()["places"]["accommodation"]["info"]["name"], "Hotel do Chiado")
        self.assertEqual(self.situation(llm)["this_turn"]["done_by_the_code"],
                         ["accommodation", "way: egress", "way: return_access"])

    def test_other_places_of_the_same_search(self):
        self.turn("Hotel suchen", extraction(suggest_kind="accommodation"),
                  search(kind="accommodation", **AIRPORT, category="hotel"),
                  answer("Hier sind Hotels.", "Welches?", "pick"))
        reply, llm = self.turn(
            "Die gefallen mir nicht, zeig mir andere", extraction(intent="other"),
            search(kind="accommodation", **AIRPORT, category="hotel", offset=2),
            answer("Hier sind weitere.", "Passt eines davon?", "pick"),
        )
        # The model was told where the last search stands and how to continue it.
        last = self.situation(llm)["last_list"]
        self.assertEqual((last["kind"], last["next_offset"], last["has_more"]), ("accommodation", 2, True))
        self.assertEqual(last["query"], {"kind": "accommodation", **AIRPORT, "category": "hotel"})
        self.assertEqual(last["places_shown"], ["1. Hotel do Chiado", "2. Lisbon Lounge Hostel"])
        self.assertEqual(self.box.searches()[-1]["offset"], 2)
        self.assertEqual(reply["suggestions"]["offset"], 2)

    def test_coordinates_the_code_does_not_know_are_refused(self):
        reply, llm = self.turn(
            "Hotels in Sintra", extraction(suggest_kind="accommodation", suggest_near="Sintra"),
            search(kind="accommodation", latitude=38.80, longitude=-9.38),
            answer("Dort konnte ich nicht suchen."),
        )
        refused = llm.calls[-1]["tool_results"][0]["result"]
        self.assertEqual(refused["status"], "invalid")
        self.assertIn("find_location", refused["message"])
        # The tool server was never asked with made-up coordinates.
        self.assertEqual(self.box.calls, [])
        self.assertIsNone(reply["suggestions"])

    def test_a_list_of_sights_for_a_day_and_without_one(self):
        reply, _ = self.turn(
            "Was kann ich mir am Samstag ansehen?", extraction(suggest_kind="sights", plan_date="2027-05-22"),
            search(kind="sights", **AIRPORT, day="2027-05-22"),
            answer("Hier sind Sehenswürdigkeiten.", "Welche möchtest du?", "pick"),
        )
        self.assertEqual(reply["suggestions"]["date"], "2027-05-22")
        self.assertIn("Sehenswürdigkeiten am Samstag, 22.05., in der Nähe von Aeroporto de Lisboa (LIS):", reply["content"])
        # `day` is the backend's own argument and never reaches the tool server.
        self.assertNotIn("day", self.box.searches()[-1])
        self.session.refresh_from_db()
        self.assertEqual(self.session.talk_day, "2027-05-22")

        reply, _ = self.turn(
            "Was gibt es denn generell zu sehen?", extraction(suggest_kind="sights"),
            search(kind="sights", **AIRPORT),
            answer("Hier ist eine Auswahl.", "An welchem Tag möchtest du etwas davon machen?", "day"),
        )
        self.assertIsNone(reply["suggestions"]["date"])
        self.assertIn("Sehenswürdigkeiten in der Nähe von Aeroporto de Lisboa (LIS):", reply["content"])

    def test_a_day_outside_the_stay_is_dropped_from_the_list(self):
        reply, _ = self.turn(
            "Sehenswürdigkeiten am 30.06.", extraction(suggest_kind="sights"),
            search(kind="sights", **AIRPORT, day="2027-06-30"),
            answer("Hier ist eine Auswahl."),
        )
        self.assertIsNone(reply["suggestions"]["date"])

    # -- picking without a day ---------------------------------------------------

    def test_a_pick_from_a_list_without_a_day_waits_for_the_day(self):
        self.turn("Was gibt es zu sehen?", extraction(suggest_kind="sights"),
                  search(kind="sights", **AIRPORT),
                  answer("Hier ist eine Auswahl.", "Welche?", "pick"))
        # The model asks something else; the code needs the day, so its own question is used.
        reply, llm = self.turn("Nummer 1", extraction(picked_place=1),
                               answer("Gute Wahl.", "Wo übernachtest du?", "accommodation"),
                               selected_day="2027-05-24")
        self.assertEqual(self.items(), [])
        self.assertEqual(reply["content"], "Gute Wahl.\nAn welchem Tag möchtest du „Castelo de São Jorge“ einplanen?")
        self.assertEqual(self.situation(llm)["must_ask"]["topic"], "day")
        # The day open in the plan was offered to the model, not taken silently.
        self.assertEqual(self.situation(llm)["day_open_in_plan"], "2027-05-24")

        reply, llm = self.turn("Samstag", extraction(plan_date="2027-05-22"),
                               answer("Eingetragen.", "Um wie viel Uhr?", "time"))
        self.assertIn("Asked field: plan_date", llm.calls[0]["system"])
        self.assertIn("Days of the stay: 2027-05-20 Thursday", llm.calls[0]["system"])
        [item] = self.items()
        self.assertEqual((item["date"], item["title"], item["start"]), ("2027-05-22", "Castelo de São Jorge", None))
        self.assertIn("Eingetragen: Samstag, 22.05. · Castelo de São Jorge (noch ohne Uhrzeit)", reply["content"])
        # Now the time is what the code needs.
        self.assertEqual(self.situation(llm)["must_ask"]["topic"], "time")
        reply, llm = self.turn("10 uhr", extraction(plan_time="10:00"), answer("Steht drin."))
        self.assertIn("Asked field: plan_time", llm.calls[0]["system"])
        self.assertEqual(self.items()[0]["start"], "10:00")

    def test_a_day_outside_the_stay_keeps_the_pick_waiting(self):
        self.turn("Was gibt es zu sehen?", extraction(suggest_kind="sights"),
                  search(kind="sights", **AIRPORT), answer("Auswahl.", "Welche?", "pick"))
        self.turn("Nummer 1", extraction(picked_place=1), answer("Ok.", "Welcher Tag?", "day"))
        self.turn("am 30. Juni", extraction(plan_date="2027-06-30"), answer("Das liegt außerhalb.", "Welcher Tag?", "day"))
        self.assertEqual(self.items(), [])
        self.turn("Samstag", extraction(plan_date="2027-05-22"), answer("Eingetragen."))
        self.assertEqual(len(self.items()), 1)

    # -- what the model may not do -------------------------------------------------

    def test_a_price_or_a_time_of_its_own_is_replaced_by_the_sentence_of_the_code(self):
        reply, _ = self.turn(
            HOME, extraction(home_address="Florastraße 10, Pankow"),
            answer("Dein Taxi kostet 35 € und fährt um 07:15 Uhr.", "Das Hotel Ritz hat ab 99 Euro Zimmer frei, soll ich buchen?", "accommodation"),
        )
        lines = reply["content"].split("\n")
        self.assertEqual(lines[0], texts.PROGRESS)
        self.assertNotIn("35 €", reply["content"])
        self.assertNotIn("Ritz", reply["content"])
        self.assertTrue(self.log.warning.called)

    def test_a_time_that_the_code_showed_may_be_repeated(self):
        reply, _ = self.turn(
            HOME, extraction(home_address="Florastraße 10, Pankow"),
            answer("Dein Weg ist geplant, du bist um 04:00 Uhr am Flughafen."),
        )
        self.assertEqual(reply["content"].split("\n")[0], "Dein Weg ist geplant, du bist um 04:00 Uhr am Flughafen.")

    def test_a_declined_topic_is_remembered_and_not_offered_again(self):
        _, llm = self.turn(
            "Ein Hotel habe ich schon, darum kümmere ich mich selbst", extraction(intent="other"),
            {"tool_calls": [{"name": "note_topic", "args": {"topic": "accommodation", "status": "declined"}}]},
            answer("Alles klar."),
        )
        self.assertEqual(llm.calls[-1]["tool_results"][0]["result"], {"status": "ok"})
        self.session.refresh_from_db()
        self.assertEqual(self.session.topic_notes, {"accommodation": "declined"})
        _, llm = self.turn("Danke", extraction(intent="smalltalk"), answer("Gern."))
        situation = self.situation(llm)
        self.assertEqual(situation["topic_notes"], {"accommodation": "declined"})
        self.assertNotIn("accommodation", [point["topic"] for point in situation["open_points"]])
        # "open" takes the note back.
        self.turn("Doch, such mir bitte eins", extraction(intent="other"),
                  {"tool_calls": [{"name": "note_topic", "args": {"topic": "accommodation", "status": "open"}}]},
                  answer("Gern."))
        self.session.refresh_from_db()
        self.assertEqual(self.session.topic_notes, {})

    def test_an_unknown_tool_or_topic_is_answered_not_run(self):
        _, llm = self.turn(
            "Buch mir das Hotel", extraction(intent="other"),
            {"tool_calls": [{"name": "book_hotel", "args": {}},
                            {"name": "note_topic", "args": {"topic": "weather", "status": "declined"}}]},
            answer("Buchen kann ich nicht."),
        )
        self.assertEqual([entry["result"]["status"] for entry in llm.calls[-1]["tool_results"]], ["invalid", "invalid"])
        self.assertEqual(self.box.calls, [])

    # -- when the LLM or the tools fail ---------------------------------------------

    def test_a_model_that_fails_while_leading_falls_back_to_the_fixed_texts(self):
        reply, _ = self.turn(HOME, extraction(home_address="Florastraße 10, Pankow"),
                             LLMUnavailable("down"), LLMUnavailable("down"), "Alles klar, eingetragen:")
        # The fixed path: one sentence, the facts, the fixed question.
        self.assertEqual(reply["content"].split("\n")[0], "Alles klar, eingetragen:")
        self.assertTrue(reply["content"].endswith(texts.DOOR_QUESTIONS["accommodation_address"].format(
            origin="Berlin", destination="Lissabon")))
        self.assertEqual(self.plan()["places"]["home"]["label"], "Florastraße 10, 13187 Berlin")

    def test_a_tool_server_that_is_down_lets_the_code_search_itself(self):
        self.box.down = True
        reply, _ = self.turn("Unterkunft suchen", extraction(suggest_kind="accommodation"), "Gern:")
        # The code's own search through the Journey Planner, with its fixed closing.
        self.assertEqual(self.planner.place_searches[-1]["kind"], "accommodation")
        self.assertEqual(reply["suggestions"]["kind"], "accommodation")
        self.assertTrue(reply["content"].endswith(texts.PLACE_LIST_CLOSING["accommodation"]))

    def test_a_search_that_fails_inside_the_turn_falls_back_too(self):
        box = self.box

        def call(name, args):
            box.calls.append((name, args))
            raise ToolError("down")

        with patch.object(box, "call", call):
            reply, _ = self.turn("Unterkunft suchen", extraction(suggest_kind="accommodation"),
                                 search(kind="accommodation", **AIRPORT), "Gern:")
        self.assertEqual(reply["suggestions"]["kind"], "accommodation")
        self.assertEqual(self.planner.place_searches[-1]["kind"], "accommodation")


@override_settings(LLM_PROVIDER="offline")
class WhoLeadsTests(Conversation):
    """The LLM only leads when it can: tools, a tool server, not switched off, a chosen flight."""

    with_hotel = False

    def led(self, llm):
        with patch("planning.views.get_llm_client", return_value=llm), \
                patch("agent.main_agent.McpToolBox", return_value=FakeToolBox()):
            self.post("Danke")
        return any(call.get("tools") for call in llm.calls)

    def script(self):
        return [extraction(intent="smalltalk"), "Gern."]

    @override_settings(MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="auto")
    def test_with_tools_and_a_server_the_llm_leads(self):
        self.assertTrue(self.led(FakeLLM(self.script(), tools=True)))

    @override_settings(MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="auto")
    def test_a_model_without_tools_keeps_the_fixed_path(self):
        self.assertFalse(self.led(FakeLLM(self.script())))

    @override_settings(MCP_SERVER_URL="", AGENT_MODE="auto")
    def test_without_a_tool_server_the_fixed_path(self):
        self.assertFalse(self.led(FakeLLM(self.script(), tools=True)))

    @override_settings(MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="form")
    def test_switched_off_the_fixed_path(self):
        self.assertFalse(self.led(FakeLLM(self.script(), tools=True)))

    @override_settings(MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="auto")
    def test_the_offline_stand_in_never_leads(self):
        from llm.offline import OfflineLLM

        self.assertFalse(conversation.enabled(OfflineLLM()))


class ParseTests(SimpleTestCase):
    def test_two_parts_and_the_topic(self):
        self.assertEqual(conversation.parse("Eingetragen.\n---\nWo übernachtest du?\nASK: accommodation"),
                         ("Eingetragen.", "Wo übernachtest du?", "accommodation"))

    def test_line_breaks_and_spaces_are_tidied(self):
        self.assertEqual(conversation.parse("  Eins.\nZwei. \n ---- \n Drei?\n\nask: Time \n"),
                         ("Eins. Zwei.", "Drei?", "time"))

    def test_one_part_only(self):
        self.assertEqual(conversation.parse("Gern, viel Spaß!"), ("Gern, viel Spaß!", "", None))
        self.assertEqual(conversation.parse("Gern.\nASK: none"), ("Gern.", "", None))

    def test_an_unknown_topic_is_none(self):
        self.assertEqual(conversation.parse("A\n---\nB?\nASK: weather"), ("A", "B?", None))


class ToolBoxTests(SimpleTestCase):
    """agent/toolbox.py against a fake HTTP server that speaks the protocol."""

    class Response(io.BytesIO):
        def __init__(self, body, content_type="application/json", session=None):
            super().__init__(body.encode("utf-8"))
            self.headers = {"Content-Type": content_type, **({"Mcp-Session-Id": session} if session else {})}

    def server(self, *answers):
        sent = []
        queue = list(answers)

        def opener(request, timeout):
            message = json.loads(request.data)
            sent.append({"method": message["method"], "params": message.get("params"), "id": message.get("id"),
                         "headers": dict(request.header_items()), "timeout": timeout})
            if message["method"] == "initialize":
                return self.Response(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {}}), session="abc")
            if message["method"].startswith("notifications/"):
                return self.Response("")
            value = queue.pop(0)
            if isinstance(value, Exception):
                raise value
            return value if isinstance(value, self.Response) else self.Response(
                json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": value}))

        opener.sent = sent
        return opener

    def box(self, opener):
        return McpToolBox("http://mcp.test/mcp", timeout_seconds=9, opener=opener)

    def test_lists_the_tools_after_one_handshake(self):
        opener = self.server(
            {"tools": [{"name": "search_places", "description": "Places.", "inputSchema": {"type": "object"}},
                       {"description": "no name: skipped"}]},
            {"tools": []},
        )
        box = self.box(opener)
        tools = box.tools()
        self.assertEqual(tools, [Tool("search_places", "Places.", {"type": "object"})])
        box.tools()
        self.assertEqual([entry["method"] for entry in opener.sent],
                         ["initialize", "notifications/initialized", "tools/list", "tools/list"])
        first = opener.sent[0]
        self.assertEqual(first["params"]["clientInfo"]["name"], "traveller-backend")
        self.assertEqual(first["timeout"], 9)
        self.assertIn("text/event-stream", first["headers"]["Accept"])
        # The session the server named is sent with every later request; a notification has no id.
        self.assertEqual(opener.sent[2]["headers"]["Mcp-session-id"], "abc")
        self.assertIsNone(opener.sent[1]["id"])

    def test_a_call_returns_the_json_the_tool_wrote(self):
        opener = self.server({"content": [{"type": "text", "text": '{"status": "ok", "places": []}'}], "isError": False})
        self.assertEqual(self.box(opener).call("search_places", {"kind": "sights"}), {"status": "ok", "places": []})
        self.assertEqual(opener.sent[-1]["params"], {"name": "search_places", "arguments": {"kind": "sights"}})

    def test_cloud_run_mcp_uses_a_token_for_the_service_origin(self):
        opener = self.server({"tools": []})
        origin = "https://traveller-mcp-server-95404614849.europe-west1.run.app"
        tokens = [io.BytesIO(b"mcp-test-token") for _ in range(3)]
        with patch("agent.run_identity.urllib.request.urlopen", side_effect=tokens) as identity:
            self.assertEqual(McpToolBox(origin + "/mcp", timeout_seconds=9, opener=opener,
                                        use_cloud_run_iam=True).tools(), [])
        self.assertEqual(identity.call_count, 3)
        self.assertIn("audience=https%3A%2F%2Ftraveller-mcp-server", identity.call_args.args[0].full_url)
        self.assertTrue(all(call["headers"]["Authorization"] == "Bearer mcp-test-token" for call in opener.sent))

    def test_structured_content_wins_and_a_wrapped_result_is_unwrapped(self):
        opener = self.server({"structuredContent": {"result": {"status": "ok"}}, "content": []},
                             {"structuredContent": {"status": "ok", "total": 3}})
        box = self.box(opener)
        self.assertEqual(box.call("a", {}), {"status": "ok"})
        self.assertEqual(box.call("a", {}), {"status": "ok", "total": 3})

    def test_an_answer_as_an_event_stream_is_read(self):
        stream = 'event: message\ndata: {"jsonrpc": "2.0", "id": 1, "result": {"tools": []}}\n\n'
        opener = self.server(self.Response(stream, content_type="text/event-stream"))
        self.assertEqual(self.box(opener).tools(), [])

    def test_an_error_of_the_tool_is_an_answer_for_the_model(self):
        opener = self.server({"content": [{"type": "text", "text": "kind must be sights"}], "isError": True})
        self.assertEqual(self.box(opener).call("search_places", {}), {"status": "error", "message": "kind must be sights"})

    def test_failures_are_tool_errors(self):
        cases = (
            urllib.error.URLError(ConnectionRefusedError("refused")),
            urllib.error.HTTPError("http://mcp.test/mcp", 500, "error", {}, io.BytesIO(b"")),
            self.Response("<html>"),
            self.Response(json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "no"}})),
            self.Response(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": []}})),
        )
        for value in cases:
            with self.subTest(value=value), patch("agent.toolbox.logger"), self.assertRaises(ToolError):
                self.box(self.server(value)).call("search_places", {})


class RunToolsTests(SimpleTestCase):
    """llm/base.py: the loop of model call, tool call, model call."""

    TOOLS = [SEARCH_TOOL]

    def run_tools(self, llm, execute=None, **options):
        with patch("llm.base.logger"):
            return llm.run_tools([Message("user", "Hotels?")], system="s", tools=self.TOOLS,
                                 execute=execute or (lambda name, args: {"status": "ok", "echo": args}), **options)

    def test_calls_are_run_and_shown_to_the_model_until_it_answers(self):
        llm = FakeLLM([search(kind="sights"), search(kind="restaurants"), "Fertig."], tools=True)
        outcome = self.run_tools(llm)
        self.assertEqual(outcome.text, "Fertig.")
        self.assertEqual([(call.name, call.args, call.result["echo"]) for call in outcome.calls],
                         [("search_places", {"kind": "sights"}, {"kind": "sights"}),
                          ("search_places", {"kind": "restaurants"}, {"kind": "restaurants"})])
        # The third model call saw both results.
        self.assertEqual(len(llm.calls[2]["tool_results"]), 2)

    def test_after_the_last_round_the_model_must_answer_without_tools(self):
        llm = FakeLLM([search(kind="sights")] * 2 + [{"tool_calls": [{"name": "search_places", "args": {}}], "text": "Genug gesucht."}], tools=True)
        ran = []
        outcome = self.run_tools(llm, execute=lambda name, args: ran.append(name) or {"status": "ok"}, max_rounds=2)
        self.assertEqual(outcome.text, "Genug gesucht.")
        self.assertEqual((len(ran), [call["final"] for call in llm.calls]), (2, [False, False, True]))

    def test_zero_round_and_call_limits_do_not_force_an_early_final_step(self):
        llm = FakeLLM([search(kind="sights")] * 5 + ["Fertig."], tools=True)
        ran = []
        outcome = self.run_tools(
            llm, execute=lambda name, args: ran.append(name) or {"status": "ok"},
            max_rounds=0, max_calls=0,
        )
        self.assertEqual(outcome.text, "Fertig.")
        self.assertEqual(len(ran), 5)
        self.assertEqual(len(outcome.calls), 5)
        self.assertFalse(any(call["final"] for call in llm.calls))

    def test_no_text_at_the_end_is_an_invalid_answer(self):
        from llm import LLMInvalidResponse

        with self.assertRaises(LLMInvalidResponse):
            self.run_tools(FakeLLM(["   "], tools=True))

    def test_a_failing_model_call_is_retried_like_any_other(self):
        llm = FakeLLM([LLMUnavailable("down"), "Da bin ich."], tools=True)
        self.assertEqual(self.run_tools(llm).text, "Da bin ich.")

    def test_a_client_without_tools_says_so(self):
        from llm import LLMError

        with self.assertRaises(LLMError):
            self.run_tools(FakeLLM(["x"]))


class GeminiToolTests(SimpleTestCase):
    """llm/gemini.py: how a conversation with tools is sent and read."""

    def make(self):
        return GeminiClient(api_key="k", model="m", endpoint="https://llm.test/{model}", timeout_seconds=5)

    def test_tools_go_out_as_function_declarations_and_calls_come_back(self):
        client = self.make()
        state = client._tool_start([Message("user", "Hotels?"), Message("assistant", "Wo?")], "system text", [SEARCH_TOOL])
        model_turn = {"role": "model", "parts": [
            {"text": "ich überlege", "thought": True},
            {"functionCall": {"name": "search_places", "args": {"kind": "sights"}, "id": "call-1"},
             "thoughtSignature": "sig-1"},
        ]}
        with patch.object(client, "_post", return_value={"candidates": [{"content": model_turn}],
                                                         "usageMetadata": {"promptTokenCount": 7}}) as post:
            generation, (text, calls) = client._tool_step(state, final=False)
        body = post.call_args.args[0]
        self.assertEqual(body["tools"], [{"functionDeclarations": [{
            "name": "search_places", "description": "Places around a point.",
            "parametersJsonSchema": SEARCH_TOOL.parameters,
        }]}])
        self.assertEqual(body["systemInstruction"], {"parts": [{"text": "system text"}]})
        # (The list is the state itself; the model's own turn is appended to it after the call.)
        self.assertEqual([content["role"] for content in body["contents"]][:2], ["user", "model"])
        self.assertNotIn("toolConfig", body)
        # Thoughts are not text; the call is read.
        self.assertEqual((text, generation.input_tokens), ("", 7))
        self.assertEqual(calls, [ToolCall("search_places", {"kind": "sights"}, provider_id="call-1")])
        # The model's turn is kept unchanged, with its signature, and the result follows it.
        client._tool_results(state, calls, [{"status": "ok"}])
        self.assertIs(state["contents"][2], model_turn)
        self.assertEqual(state["contents"][3], {"role": "user", "parts": [
            {"functionResponse": {"name": "search_places", "response": {"status": "ok"}, "id": "call-1"}},
        ]})

    def test_the_final_step_forbids_further_calls(self):
        client = self.make()
        state = client._tool_start([Message("user", "x")], None, [SEARCH_TOOL])
        answer_turn = {"role": "model", "parts": [{"text": "Fertig."}]}
        with patch.object(client, "_post", return_value={"candidates": [{"content": answer_turn}]}) as post:
            _, (text, calls) = client._tool_step(state, final=True)
        self.assertEqual(post.call_args.args[0]["toolConfig"], {"functionCallingConfig": {"mode": "NONE"}})
        self.assertNotIn("systemInstruction", post.call_args.args[0])
        self.assertEqual((text, calls), ("Fertig.", []))

    def test_an_answer_with_neither_text_nor_call_is_invalid(self):
        from llm import LLMInvalidResponse

        client = self.make()
        for payload in ({}, {"candidates": [{"content": {"parts": []}}]}, {"candidates": [{"finishReason": "SAFETY"}]}):
            state = client._tool_start([Message("user", "x")], None, [SEARCH_TOOL])
            with self.subTest(payload=payload), patch.object(client, "_post", return_value=payload):
                with self.assertRaises(LLMInvalidResponse):
                    client._tool_step(state, final=False)
