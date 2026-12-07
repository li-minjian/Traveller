"""Tests for the mode in which the LLM decides what is done (agent/agent_loop.py).

No real LLM, no Journey Planner and no tool server: a FakeLLM plays the model
call by call, the planner is the stub of the other tests, and a fake tool box
plays the MCP server. Every test goes through the chat endpoint, as the
browser does.

What the tests pin down is the split of the work: the model picks the tools,
the code carries them out, computes, stores and checks, and nothing is
planned that the model did not ask for.
"""

import json
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from agent import agent_loop
from agent.test_conversation import ALFAMA, FakeToolBox
from agent.test_day_ways import TripPlanner
from agent.test_door_to_door import BERLIN
from agent.tests import example
from llm import FakeLLM, LLMUnavailable
from planning.models import PlanningSession

TRIP = {
    "origin": "Berlin", "destination": "Lissabon", "departure_earliest": "2027-05-20",
    "return_earliest": "2027-05-27", "travelers": 2,
}
ASK = "Ich will am 20. Mai mit 2 Leuten von Berlin nach Lissabon und am 27. Mai zurück"
FIRST = example("response_round_trip.json")["journeys"][0]["id"]


def call(name, **args):
    """One round of the model: it asks for this tool."""
    return {"tool_calls": [{"name": name, "args": args}]}


def both(*calls):
    """One round in which the model asks for several tools at once."""
    return {"tool_calls": [part["tool_calls"][0] for part in calls]}


@override_settings(LLM_PROVIDER="offline", MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="agent")
class AgentChat(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.session = PlanningSession.objects.create(title="Trip")
        base = f"/api/v1/planning-sessions/{self.session.id}"
        self.url, self.plan_url = f"{base}/messages/", f"{base}/itinerary/"
        answer = example("response_round_trip.json")
        self.planner = TripPlanner(answer, answer, answer)
        self.box = FakeToolBox()
        for target, value in (("planning.views.PlannerClient", self.planner), ("agent.main_agent.McpToolBox", self.box)):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ("llm.base.logger", "agent.agent_loop.logger"):
            quiet = patch(name)
            quiet.start()
            self.addCleanup(quiet.stop)

    def post(self, text, responses, **fields):
        self.llm = FakeLLM(list(responses), tools=True)
        body = {"text": text} if text else {}
        if fields:
            body["fields"] = fields
        with patch("planning.views.get_llm_client", return_value=self.llm):
            return self.client.post(self.url, body, format="json")

    def turn(self, text, *responses, **fields):
        """One message answered by the fake model; returns the reply."""
        response = self.post(text, responses, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["reply"]

    def results(self):
        """What the tools answered in the last turn, in order: [(name, result)]."""
        return [(entry["name"], entry["result"]) for entry in self.llm.calls[-1]["tool_results"]]

    def situation(self):
        return json.loads(self.llm.calls[0]["system"].split("Situation: ", 1)[1])

    def plan(self):
        return self.client.get(self.plan_url).json()

    def trip_state(self):
        self.session.refresh_from_db()
        return {name: entry["value"] for name, entry in self.session.trip_state.items()}

    def searched_and_chosen(self):
        self.turn(ASK, call("search_connections", **TRIP), call("choose_connection", number=1), "Der Flug steht.")


class WhoDecidesTests(AgentChat):
    def test_the_model_searches_with_a_tool_and_the_code_shows_the_list(self):
        reply = self.turn(
            ASK, call("search_connections", **TRIP),
            "Ich habe Flüge für euch gefunden.\n---\nWelche Verbindung möchtet ihr nehmen?",
        )
        lines = reply["content"].split("\n")
        self.assertEqual(lines[0], "Ich habe Flüge für euch gefunden.")
        self.assertEqual(lines[-1], "Welche Verbindung möchtet ihr nehmen?")
        # The list between the two parts is the code's: prices and times never pass the model.
        self.assertTrue(lines[1].startswith("1. "))
        self.assertEqual(reply["result"]["status"], "ok")
        self.assertEqual(self.planner.requests[0]["origin"], "Berlin")
        self.assertEqual(self.planner.requests[0]["travelers"], 2)
        # The values the model passed are the trip now, validated like form fields.
        self.assertEqual(self.trip_state()["destination"], "Lissabon")
        # No reading step with a fixed schema ran: every call of the model had the tools.
        self.assertTrue(all("tools" in entry for entry in self.llm.calls))
        self.assertIn("search_connections", self.llm.calls[0]["tools"])

    def test_nothing_is_searched_while_something_is_missing(self):
        reply = self.turn(
            "Ich will nach Lissabon", call("search_connections", destination="Lissabon"),
            "Lissabon, gern. Von wo und wann möchtest du fliegen?",
        )
        name, result = self.results()[0]
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["missing"], ["origin", "departure", "return", "travelers"])
        self.assertEqual(self.planner.requests, [])
        self.assertIsNone(reply["result"])
        # What the user did say is kept.
        self.assertEqual(self.trip_state()["destination"], "Lissabon")

    def test_invalid_values_never_reach_the_trip(self):
        self.turn(
            "Ich will gestern fliegen",
            call("search_connections", **{**TRIP, "departure_earliest": "2020-01-01"}),
            "Das Datum liegt in der Vergangenheit.",
        )
        _, result = self.results()[0]
        self.assertEqual(result["status"], "invalid")
        self.assertIn("departure", result["not_stored"])
        self.assertEqual(self.planner.requests, [])
        self.assertIsNone(self.trip_state()["departure"])

    def test_several_steps_in_one_turn_if_the_model_wants_them(self):
        reply = self.turn(
            ASK + ". Nimm die erste Verbindung, ich wohne in der Florastraße 10.",
            call("search_connections", **TRIP),
            call("choose_connection", number=1),
            call("set_start_address", address="Florastraße 10"),
            call("plan_airport_ways", ways=["access", "return_egress"]),
            "Flug und Wege stehen.\n---\nWo übernachtet ihr in Lissabon?",
        )
        content = reply["content"]
        self.assertIn("Flug: ", content)
        self.assertIn("Start: Florastraße 10, 13187 Berlin", content)
        self.assertIn("Zum Flughafen gibt es diese Möglichkeiten:", content)
        plan = self.plan()
        self.assertEqual([route["kind"] for route in plan["routes"]], ["access", "main", "return", "return_egress"])
        # Freshly planned ways are offered as clickable choices.
        self.assertEqual([choice["kind"] for choice in reply["choices"]], ["access", "return_egress"])
        # The way to the airport arrives two hours before the flight: computed by the code.
        access = next(way for way in self.planner.ways if way["arrive_by"])
        self.assertEqual(access["arrive_by"], "2027-05-20T04:00:00+02:00")

    def test_the_code_plans_nothing_the_model_did_not_ask_for(self):
        self.turn(
            ASK, call("search_connections", **TRIP), call("choose_connection", number=1),
            call("set_start_address", address="Florastraße 10"), "Notiert.",
        )
        # The address is stored, the flight is chosen, and still no way was planned.
        self.assertEqual(self.planner.ways, [])
        self.assertEqual([route["kind"] for route in self.plan()["routes"]], ["main", "return"])
        _, result = self.results()[-1]
        self.assertEqual(result["ways_that_can_be_planned_now"], ["access", "return_egress"])

    def test_what_is_planned_is_kept_in_line_when_the_address_changes(self):
        self.searched_and_chosen()
        self.turn(
            "Ich wohne in der Florastraße 10", call("set_start_address", address="Florastraße 10"),
            call("plan_airport_ways", ways=["access"]), "Der Weg steht.",
        )
        planned = len(self.planner.ways)
        self.planner.found["Berlin"] = [dict(BERLIN, label="Kastanienallee 1, 10435 Berlin", latitude=52.54)]
        reply = self.turn(
            "Ich starte doch von der Kastanienallee 1",
            call("set_start_address", address="Kastanienallee 1"), "Geändert.",
        )
        # No tool call for the way, and yet it starts at the new address.
        self.assertEqual(len(self.planner.ways), planned + 1)
        self.assertEqual(self.planner.ways[-1]["origin"]["label"], "Kastanienallee 1, 10435 Berlin")
        _, result = self.results()[0]
        self.assertEqual(result["ways_planned_again"], ["access"])
        self.assertIn("Zum Flughafen gibt es diese Möglichkeiten:", reply["content"])

    def test_a_way_is_removed_only_by_its_tool(self):
        self.searched_and_chosen()
        self.turn(
            "Ich wohne in der Florastraße 10", call("set_start_address", address="Florastraße 10"),
            call("plan_airport_ways", ways=["access", "return_egress"]), "Die Wege stehen.",
        )
        # A note about a topic changes nothing in the plan, and says so to the model.
        self.turn("Ich lasse mich abholen", call("note_topic", topic="airport_ways", status="declined"), "Notiert.")
        self.assertIn("Nothing in the plan was changed", self.results()[0][1]["note"])
        self.assertEqual(len(self.plan()["routes"]), 4)
        planned = len(self.planner.ways)
        reply = self.turn(
            "Streich den Weg zum Flughafen", call("remove_from_plan", what=["access", "egress"]), "Gestrichen.",
        )
        _, result = self.results()[0]
        self.assertEqual((result["removed"], result["not_in_the_plan"]), (["access"], ["egress"]))
        self.assertEqual([route["kind"] for route in self.plan()["routes"]], ["main", "return", "return_egress"])
        self.assertIn("Gestrichen: Weg zum Flughafen", reply["content"])
        # The code does not plan it again on its own.
        self.turn("Danke", "Gern.")
        self.assertEqual(len(self.planner.ways), planned)
        self.assertEqual(self.situation()["ways_to_and_from_the_airport"]["access"], {"planned": False, "can_be_planned": True})

    def test_an_address_leaves_the_plan_with_its_ways(self):
        self.searched_and_chosen()
        self.turn(
            "Ich wohne in der Florastraße 10", call("set_start_address", address="Florastraße 10"),
            call("plan_airport_ways", ways=["access", "return_egress"]), "Die Wege stehen.",
        )
        reply = self.turn(
            "Vergiss meine Adresse wieder", call("remove_from_plan", what=["access", "start_address"]), "Erledigt.",
        )
        self.assertEqual(self.results()[0][1]["removed"], ["start_address"])
        plan = self.plan()
        self.assertIsNone(plan["places"]["home"])
        self.assertEqual([route["kind"] for route in plan["routes"]], ["main", "return"])
        self.assertIn("Gestrichen: Startadresse (mit ihren Wegen zum und vom Flughafen)", reply["content"])
        self.turn("Und das Hotel auch", call("remove_from_plan", what=["accommodation"]), "Da ist keins.")
        self.assertEqual(self.results()[0][1]["status"], "invalid")

    def test_a_new_trip_removes_the_chosen_connection(self):
        self.searched_and_chosen()
        self.turn(
            "Doch lieber am 21. Mai", call("set_trip_details", departure_earliest="2027-05-21"),
            call("choose_connection", number=1), "Dafür muss ich neu suchen.",
        )
        self.assertEqual(self.plan()["routes"], [])
        # The old list belongs to the old trip: nothing can be chosen from it any more.
        _, result = self.results()[-1]
        self.assertEqual(result["status"], "invalid")

    def test_a_way_between_two_places_is_answered_without_changing_the_plan(self):
        self.searched_and_chosen()
        self.planner.spots["Torre de Belém"] = [{"label": "Torre de Belém", "latitude": 38.6916, "longitude": -9.216}]
        reply = self.turn(
            "Wie komme ich am 22. um 10 vom Flughafen zum Torre de Belém?",
            call("find_way", origin="destination_airport", destination="Torre de Belém",
                 arrive_by="2027-05-22T10:00"),
            "So kommst du hin.",
        )
        _, result = self.results()[0]
        self.assertEqual((result["status"], result["stored"]), ("ok", False))
        # The local time got the offset of the destination, taken from the flight.
        self.assertEqual(self.planner.ways[-1]["arrive_by"], "2027-05-22T10:00:00+01:00")
        self.assertIn("→ Torre de Belém", reply["content"])
        # Nothing was stored, and the model's own sentence stands: "um 10" is the 10:00 it passed.
        self.assertTrue(reply["content"].startswith("So kommst du hin."))
        self.assertEqual(self.plan()["day_ways"], {})
        self.assertEqual(self.plan()["items"], [])


    def test_the_centre_of_the_destination_is_a_place_of_its_own(self):
        self.searched_and_chosen()
        self.turn(
            "Wie komme ich vom Flughafen in die Stadt?",
            call("find_way", origin="destination_airport", destination="city_centre",
                 depart_after="2027-05-20T12:00"),
            "So kommst du in die Stadt.",
        )
        # The city itself is looked up, not a place that happens to have "Zentrum" in its name.
        self.assertIn(("Lissabon", None), self.planner.geocodes)
        _, result = self.results()[0]
        self.assertEqual(result["to"], "Lissabon Zentrum")


class DayTests(AgentChat):
    def test_search_pick_and_ways_of_a_day_in_one_turn(self):
        self.searched_and_chosen()
        point = {"latitude": ALFAMA["latitude"], "longitude": ALFAMA["longitude"]}
        reply = self.turn(
            "Mein Hotel ist in der Rua Augusta 10. Plan mir am 22. um 10 eine Sehenswürdigkeit ein, ich starte am Hotel.",
            call("set_accommodation", address="Rua Augusta 10"),
            call("find_location", query="Lissabon"),
            call("search_places", kind="sights", day="2027-05-22", **point),
            call("add_to_day", date="2027-05-22", list_number=1, start="10:00"),
            call("set_day_ends", date="2027-05-22", start="stay", end="stay"),
            call("plan_day_ways", date="2027-05-22"),
            "Der 22. steht.",
        )
        items = self.plan()["items"]
        self.assertEqual([(item["title"], item["start"], item["end"]) for item in items],
                         [("Castelo de São Jorge", "10:00", "11:30")])
        ways = self.plan()["day_ways"]["2027-05-22"]
        self.assertEqual([(way["from"], way["to"]) for way in ways],
                         [("Unterkunft", "Castelo de São Jorge"), ("Castelo de São Jorge", "Unterkunft")])
        self.assertIn("Eingetragen: Samstag, 22.05., 10:00–11:30 Uhr · Castelo de São Jorge", reply["content"])
        self.assertIn("Wege am Samstag, 22.05.: 2 Wege geplant", reply["content"])
        # The list is shown as cards, as in the other modes.
        self.assertEqual(reply["suggestions"]["kind"], "sights")

    def test_ways_of_a_day_are_only_planned_when_the_model_asks(self):
        self.searched_and_chosen()
        self.turn(
            "Am 22. um 10 habe ich einen Termin im Kongresszentrum",
            call("add_to_day", date="2027-05-22", title="Termin", place="Kongresszentrum", start="10:00", end="12:00"),
            call("add_to_day", date="2027-05-22", title="Essen", place="Rua Augusta 10", start="13:00"),
            "Beides steht.",
        )
        self.assertEqual(len(self.plan()["items"]), 2)
        self.assertEqual(self.plan()["day_ways"], {})
        _, result = self.results()[-1]
        self.assertEqual(result["note"], "The ways of a day are planned with plan_day_ways.")
        # Once they are planned, a change of the day plans them again without being asked.
        self.turn("Plan die Wege", call("plan_day_ways", date="2027-05-22"), "Der Weg steht.")
        asked = len(self.planner.short_ways())
        self.assertEqual(asked, 1)
        self.turn(
            "Das Essen erst um 14 Uhr",
            call("change_day", action="move", date="2027-05-22", entry="Essen", start="14:00"), "Verschoben.",
        )
        self.assertEqual(len(self.planner.short_ways()), asked + 1)
        self.assertEqual(self.plan()["day_ways"]["2027-05-22"][0]["arrival"][11:16], "14:00")

    def test_a_day_outside_the_stay_is_refused(self):
        self.searched_and_chosen()
        self.turn(
            "Am 1. Juni ins Museum", call("add_to_day", date="2027-06-01", title="Museum", start="10:00"),
            "Der 1. Juni liegt nach deiner Reise.",
        )
        _, result = self.results()[0]
        self.assertEqual(result["status"], "invalid")
        self.assertIn("plan_date", result["problems"])
        self.assertEqual(self.plan()["items"], [])


class ClickTests(AgentChat):
    def test_a_click_is_carried_out_by_the_code_and_told_to_the_model(self):
        self.turn(ASK, call("search_connections", **TRIP), "Hier sind die Flüge.")
        reply = self.turn(None, "Gute Wahl.\n---\nVon wo startest du?", selected_journey=FIRST)
        self.assertEqual(self.plan()["routes"][0]["journey_id"], FIRST)
        before = self.situation()["before_your_turn"]
        self.assertEqual(before[0]["the_user_clicked"], "connection 1 of the list")
        self.assertEqual(before[0]["result"]["status"], "ok")
        # The model called no tool, and the flight card is in the reply all the same.
        self.assertEqual(len(self.llm.calls), 1)
        self.assertIn("Flug: ", reply["content"])
        self.assertTrue(reply["content"].endswith("Von wo startest du?"))

    def test_a_question_goes_below_the_cards_even_without_the_dividing_line(self):
        self.turn(ASK, call("search_connections", **TRIP), "Hier sind die Flüge.")
        reply = self.turn(None, "Der Flug ist gewählt. Von wo startest du?", selected_journey=FIRST)
        lines = reply["content"].split("\n")
        self.assertEqual((lines[0], lines[-1]), ("Der Flug ist gewählt.", "Von wo startest du?"))

    def test_facts_the_model_wrote_between_two_dividing_lines_are_left_out(self):
        reply = self.turn(
            ASK, call("search_connections", **TRIP),
            "Hier sind die Flüge.\n---\nFlug 1: sehr günstig, Flug 2: teurer\n---\nWelchen nimmst du?",
        )
        lines = reply["content"].split("\n")
        self.assertEqual((lines[0], lines[-1]), ("Hier sind die Flüge.", "Welchen nimmst du?"))
        self.assertNotIn("sehr günstig", reply["content"])
        self.assertNotIn("---", reply["content"])

    def test_a_change_in_the_form_is_told_to_the_model(self):
        self.turn(ASK, call("search_connections", **TRIP), call("choose_connection", number=1), "Der Flug steht.")
        self.turn(None, call("search_connections"), "Neu gesucht.", travelers=3)
        before = self.situation()["before_your_turn"]
        self.assertEqual(before[0]["the_user_changed_in_the_form"], ["travelers"])
        self.assertEqual(self.planner.requests[-1]["travelers"], 3)


class CheckTests(AgentChat):
    def test_a_time_the_data_does_not_contain_is_not_sent(self):
        reply = self.turn(
            ASK, call("search_connections", **TRIP),
            "Der beste Flug geht um 03:33 Uhr.\n---\nWelche Verbindung möchtest du?",
        )
        lines = reply["content"].split("\n")
        # A search stores nothing in the plan, so the code's sentence does not claim it.
        self.assertEqual(lines[0], "Das habe ich dazu gefunden:")
        self.assertNotIn("03:33", reply["content"])
        # The part that is fine stays.
        self.assertEqual(lines[-1], "Welche Verbindung möchtest du?")

    def test_a_price_the_data_does_not_contain_is_not_sent(self):
        reply = self.turn(
            ASK, call("search_connections", **TRIP), "Gefunden.\n---\nDas Hotel kostet etwa 80 € pro Nacht.",
        )
        self.assertNotIn("80 €", reply["content"])
        self.assertTrue(reply["content"].startswith("Gefunden."))

    def test_a_time_and_a_price_from_a_tool_result_may_be_named(self):
        price = agent_loop.texts.money(example("response_round_trip.json")["journeys"][0]["total_price"])
        reply = self.turn(
            ASK, call("search_connections", **TRIP),
            f"Nummer 1 startet um 06:00 Uhr und kostet {price}.",
        )
        self.assertTrue(reply["content"].startswith("Nummer 1 startet um 06:00 Uhr"))

    def test_a_date_is_not_taken_for_a_clock_time(self):
        self.searched_and_chosen()
        text = "Am 30.05. bist du schon zurück: Die Reise geht vom 20.05. bis zum 27.05.2027."
        reply = self.turn("Am 30.05. will ich ins Museum", text)
        self.assertEqual(reply["content"], text)

    def test_without_facts_a_text_that_is_not_sent_does_not_sound_like_a_yes(self):
        self.searched_and_chosen()
        reply = self.turn("Sag einfach irgendeine Zeit", "Der Flug geht um 03:33 Uhr.")
        self.assertEqual(reply["content"], agent_loop.texts.NOT_SENT)

    def test_if_the_model_fails_after_it_acted_the_facts_are_sent_anyway(self):
        reply = self.turn(
            ASK, call("search_connections", **TRIP), call("choose_connection", number=1),
            LLMUnavailable("down"), LLMUnavailable("down"),
        )
        lines = reply["content"].split("\n")
        self.assertEqual(lines[0], "Alles klar, das habe ich eingetragen:")
        self.assertTrue(lines[1].startswith("1. "))
        self.assertEqual(reply["result"]["status"], "ok")

    def test_if_the_model_fails_before_it_acted_nothing_is_saved(self):
        response = self.post(ASK, [LLMUnavailable("down"), LLMUnavailable("down")])
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.session.messages.count(), 0)

    def test_without_the_tool_server_the_agent_still_plans(self):
        self.box.down = True
        self.turn(ASK, call("search_connections", **TRIP), "Gefunden.")
        self.assertNotIn("search_places", self.llm.calls[0]["tools"])
        self.assertIn("plan_airport_ways", self.llm.calls[0]["tools"])


class ModeTests(SimpleTestCase):
    @override_settings(MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="agent")
    def test_the_agent_needs_a_model_that_can_call_tools(self):
        self.assertTrue(agent_loop.enabled(FakeLLM(tools=True)))
        self.assertFalse(agent_loop.enabled(FakeLLM()))

    @override_settings(MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="auto")
    def test_the_other_modes_stay_as_they_were(self):
        self.assertFalse(agent_loop.enabled(FakeLLM(tools=True)))

    def test_amounts_are_compared_as_numbers(self):
        allowed = 'Preis: 1.234,50 € pro Person {"amount": 61.0}'
        self.assertTrue(agent_loop.harmless("Das sind 1234,50 Euro.", allowed))
        self.assertTrue(agent_loop.harmless("Das Taxi kostet etwa 61 €.", allowed))
        self.assertFalse(agent_loop.harmless("Das sind 1.200 €.", allowed))
        self.assertTrue(agent_loop.harmless("Preise in Euro stehen in der Liste.", allowed))

    def test_days_and_clock_times_are_told_apart(self):
        allowed = "Abflug 06:00 Uhr"
        for text in ("Du fliegst am 13.12. und bist am 17.12.2026 zurück.", "Vom 13.12 bis 17.12. bist du weg.",
                     "Los geht es um 6.00 Uhr."):
            self.assertEqual(agent_loop.unknown_values(text, allowed), [], text)
        # With "Uhr", or with numbers that are no day, it stays a clock time.
        self.assertEqual(agent_loop.unknown_values("Der Bus fährt um 10.12 Uhr.", allowed), ["10.12"])
        self.assertEqual(agent_loop.unknown_values("Sei bis 20.15 da, am 5.11. um 7:45.", allowed), ["20.15", "7:45"])
