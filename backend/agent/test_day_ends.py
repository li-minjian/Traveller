"""Tests for the two ends of a day and for clicks in the plan.

Nothing is assumed about a day at the destination: whether it starts at the
accommodation and whether the user goes back there afterwards is said by the
user, in the chat or with a click in the plan. Until then no way from or to
the accommodation is planned, and the answer says what is open.

An entry without a time is an open idea of its day. The plan shows it apart
from the timeline; a time picked there, or a click on "remove", arrives as
`fields.entry` and counts like the same thing said in words.

No LLM and no Journey Planner unless a test says so: the rule-based
OfflineLLM reads the messages, the planner is the stub of the day-way tests.
"""

import json
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from agent import day_plan, day_ways, texts
from agent.test_conversation import FakeToolBox, answer
from agent.test_day_ways import HOME, HOTEL, Conversation
from agent.test_door_to_door import LISBON
from agent.tests import example, extraction
from llm import FakeLLM
from llm.offline import extract
from planning.itinerary import Itinerary, load_itinerary, save_itinerary
from planning.models import PlanningSession

CONFERENCE = "Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum"
DAY = "2027-05-22"
OPEN_BOTH = "   Offen: ob du an der Unterkunft startest und ob du danach dorthin zurückgehst."


@override_settings(LLM_PROVIDER="offline")
class NothingAssumedTests(Conversation):
    days_at_hotel = False

    def ends(self, date=DAY):
        return self.plan()["day_ends"].get(date)

    def test_one_entry_plans_no_way_and_says_what_is_open(self):
        reply = self.say(CONFERENCE)
        self.assertEqual(self.planner.short_ways(), [])
        self.assertEqual(self.ways(DAY), [])
        self.assertIn(f"Wege am Samstag, 22.05.: noch keiner geplant\n{OPEN_BOTH}", reply["content"])
        self.assertEqual(self.ends(), {"start": "open", "end": "open"})

    def test_the_way_between_two_entries_is_planned_all_the_same(self):
        self.say(CONFERENCE)
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        reply = self.say("Nummer 1 um 19 Uhr")
        self.assertIn(
            "Wege am Samstag, 22.05.: 1 Weg geplant\n"
            "   18:48–19:00 Uhr · Kongresszentrum → Aqui há Peixe · zu Fuß · 12 min\n"
            f"{OPEN_BOTH}",
            reply["content"],
        )
        self.assertEqual([(way["from"], way["to"]) for way in self.ways(DAY)], [("Kongresszentrum", "Aqui há Peixe")])

    def test_a_day_without_entries_has_no_ends_in_the_plan(self):
        self.assertEqual(self.plan()["day_ends"], {})

    # -- clicks in the plan ---------------------------------------------------

    def test_a_click_starts_the_day_at_the_accommodation(self):
        self.say(CONFERENCE)
        response = self.post(day_ends={"date": DAY, "start": "stay"})
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        # The click shows up in the chat as what it says.
        self.assertEqual(body["user_message"]["content"], "Am Samstag, 22.05. starte ich an der Unterkunft.")
        content = body["reply"]["content"]
        self.assertIn("Tagesablauf am Samstag, 22.05.: Du startest an der Unterkunft.", content)
        self.assertIn(
            "Wege am Samstag, 22.05.: 1 Weg geplant\n"
            "   09:48–10:00 Uhr · Unterkunft → Kongresszentrum · zu Fuß · 12 min\n"
            "   Offen: ob du danach zur Unterkunft zurückgehst.",
            content,
        )
        self.assertEqual(self.ends(), {"start": "stay", "end": "open"})
        self.assertEqual([way["position"] for way in self.ways(DAY)], [0])

    def test_both_ends_in_one_click_and_taking_one_back(self):
        self.say(CONFERENCE)
        reply = self.say(day_ends={"date": DAY, "start": "stay", "end": "stay"})
        self.assertIn(
            "Tagesablauf am Samstag, 22.05.: Du startest an der Unterkunft und gehst danach dorthin zurück.",
            reply["content"],
        )
        self.assertIn("Wege am Samstag, 22.05.: 2 Wege geplant", reply["content"])
        self.assertNotIn("Offen:", reply["content"])
        self.assertEqual([way["position"] for way in self.ways(DAY)], [0, None])

        response = self.post(day_ends={"date": DAY, "end": "open"})
        body = response.json()
        self.assertEqual(body["user_message"]["content"], "Am Samstag, 22.05. ist offen, wohin ich danach gehe.")
        self.assertIn("Tagesablauf am Samstag, 22.05.: Wohin es danach geht, ist wieder offen.", body["reply"]["content"])
        self.assertEqual(self.ends(), {"start": "stay", "end": "open"})
        self.assertEqual([way["position"] for way in self.ways(DAY)], [0])

    def test_only_the_end(self):
        self.say(CONFERENCE)
        reply = self.say(day_ends={"date": DAY, "end": "stay"})
        self.assertIn("Tagesablauf am Samstag, 22.05.: Danach geht es zurück zur Unterkunft.", reply["content"])
        self.assertIn("   18:00–18:12 Uhr · Kongresszentrum → Unterkunft · zu Fuß · 12 min\n"
                      "   Offen: ob du an der Unterkunft startest.", reply["content"])

    def test_another_day_is_not_touched(self):
        self.say(CONFERENCE)
        self.say("Am 23.05.2027 habe ich von 9 bis 12 Uhr einen Workshop im Kongresszentrum")
        self.say(day_ends={"date": DAY, "start": "stay", "end": "stay"})
        self.assertEqual(self.ends("2027-05-23"), {"start": "open", "end": "open"})
        self.assertEqual(self.ways("2027-05-23"), [])

    def test_wrong_clicks_are_rejected_and_change_nothing(self):
        self.say(CONFERENCE)
        before = self.plan()
        wrong = (
            {"date": "morgen", "start": "stay"}, {"date": DAY}, {"date": DAY, "start": "hotel"},
            {"date": DAY, "start": "stay", "via": "park"}, {"start": "stay"}, "stay", [],
        )
        for clicked in wrong:
            with self.subTest(clicked=clicked):
                response = self.post(day_ends=clicked)
                self.assertEqual(response.status_code, 400)
                self.assertIn("day_ends", response.json()["error"]["fields"]["fields"])
        # A click is sent on its own: not with a text, and not two clicks at once.
        self.assertEqual(self.post("und sonst?", day_ends={"date": DAY, "start": "stay"}).status_code, 400)
        both = self.post(day_ends={"date": DAY, "start": "stay"},
                         entry={"date": DAY, "title": "Konferenz", "start": "11:00"})
        self.assertEqual(both.status_code, 400)
        self.assertEqual(self.plan(), before)

    def test_a_day_outside_the_stay_is_explained(self):
        self.say(CONFERENCE)
        reply = self.say(day_ends={"date": "2027-06-10", "start": "stay"})
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Tag.", reply["content"])
        self.assertEqual(self.plan()["day_ends"], {DAY: {"start": "open", "end": "open"}})

    # -- said in the chat -----------------------------------------------------

    def test_said_in_words_with_the_day(self):
        self.say(CONFERENCE)
        places = self.plan()["places"]
        reply = self.say("Am 22.05.2027 starte ich am Hotel")
        self.assertIn("Tagesablauf am Samstag, 22.05.: Du startest an der Unterkunft.", reply["content"])
        self.assertEqual(self.ends(), {"start": "stay", "end": "open"})
        # Neither an address nor another travel date came out of that sentence.
        self.assertEqual(self.plan()["places"], places)
        self.assertEqual(len(self.planner.requests), 1)

    def test_said_in_words_about_the_day_open_in_the_plan(self):
        self.say(CONFERENCE)
        reply = self.say("Danach gehe ich zurück zur Unterkunft", selected_day=DAY)
        self.assertIn("Tagesablauf am Samstag, 22.05.: Danach geht es zurück zur Unterkunft.", reply["content"])
        self.assertEqual(self.ends(), {"start": "open", "end": "stay"})
        # "gehe ich zurück" is not about walking back to the airport.
        self.assertEqual(self.plan()["modes"]["return_access"], "transit")

    def test_without_a_day_the_one_day_with_a_timed_entry_is_meant(self):
        self.say(CONFERENCE)
        reply = self.say("Ich starte am Hotel und gehe danach dorthin zurück")
        self.assertIn("Du startest an der Unterkunft und gehst danach dorthin zurück.", reply["content"])
        self.assertEqual(self.ends(), {"start": "stay", "end": "stay"})

    def test_without_a_day_and_two_days_to_choose_from_the_agent_asks(self):
        self.say(CONFERENCE)
        self.say("Am 23.05.2027 habe ich von 9 bis 12 Uhr einen Workshop im Kongresszentrum")
        # The last reply was about the 23rd: that day is meant.
        reply = self.say("Ich starte am Hotel")
        self.assertIn("Tagesablauf am Sonntag, 23.05.", reply["content"])
        # Nothing in between that points to a day: the agent asks.
        self.say("Danke!")
        reply = self.say("Danach zurück zur Unterkunft")
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Tag.", reply["content"])

    # -- the two days that need no saying -------------------------------------

    def test_the_day_of_the_arrival_starts_at_the_accommodation(self):
        # At the accommodation at 14:35 (way from the airport).
        reply = self.say("Am 20.05.2027 habe ich von 16 bis 18 Uhr ein Treffen im Kongresszentrum")
        self.assertIn(
            "Wege am Donnerstag, 20.05.: 1 Weg geplant\n"
            "   15:48–16:00 Uhr · Unterkunft → Kongresszentrum · zu Fuß · 12 min\n"
            "   Offen: ob du danach zur Unterkunft zurückgehst.",
            reply["content"],
        )
        self.assertEqual(self.ends("2027-05-20"), {"start": "stay", "end": "open"})


@override_settings(LLM_PROVIDER="offline")
class WithoutAccommodationTests(Conversation):
    with_hotel = False
    days_at_hotel = False

    def test_a_click_without_an_accommodation_is_explained(self):
        self.say(CONFERENCE)
        reply = self.say(day_ends={"date": DAY, "start": "stay"})
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Start und Ende des Tages.", reply["content"])
        self.assertEqual(self.plan()["day_ends"], {DAY: {"start": "open", "end": "open"}})

    def test_what_is_open_is_not_listed_without_an_accommodation(self):
        reply = self.say(CONFERENCE)
        self.assertNotIn("Wege am", reply["content"])
        self.assertNotIn("Offen:", reply["content"])


@override_settings(LLM_PROVIDER="offline")
class EntryClickTests(Conversation):
    """A time picked on an open idea of a day, and "remove", as clicks."""

    days_at_hotel = False
    CASTLE = "Castelo de São Jorge"

    def setUp(self):
        super().setUp()
        self.say("Was kann ich mir am 22.05.2027 ansehen?")
        self.say("Nummer 1")

    def castle(self):
        return next((item for item in self.items() if item["title"] == self.CASTLE), None)

    def test_a_time_for_an_open_idea(self):
        self.assertIsNone(self.castle()["start"])
        response = self.post(entry={"date": DAY, "title": self.CASTLE, "start": "14:00"})
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["user_message"]["content"], "„Castelo de São Jorge“ am Samstag, 22.05. um 14:00 Uhr.")
        # Not "moved": it had no time before.
        self.assertIn("Eingetragen: Samstag, 22.05., 14:00–15:30 Uhr · Castelo de São Jorge", body["reply"]["content"])
        self.assertNotIn("Verschoben", body["reply"]["content"])
        self.assertEqual((self.castle()["start"], self.castle()["end"]), ("14:00", "15:30"))
        # What is known about the place is kept.
        self.assertEqual(self.castle()["place"]["id"], "osm-W102")
        # The question for the time of that entry is answered with it.
        self.session.refresh_from_db()
        self.assertIsNone(self.session.awaiting_time)

    def test_a_time_with_an_end(self):
        reply = self.say(entry={"date": DAY, "title": self.CASTLE, "start": "09:30", "end": "12:00"})
        self.assertIn("Eingetragen: Samstag, 22.05., 09:30–12:00 Uhr · Castelo de São Jorge", reply["content"])

    def test_another_time_for_a_timed_entry_is_a_move(self):
        self.say(entry={"date": DAY, "title": self.CASTLE, "start": "14:00"})
        reply = self.say(entry={"date": DAY, "title": self.CASTLE, "start": "16:00"})
        self.assertIn("Verschoben: Castelo de São Jorge · jetzt Samstag, 22.05., 16:00–17:30 Uhr", reply["content"])

    def test_remove(self):
        response = self.post(entry={"date": DAY, "title": self.CASTLE, "remove": True})
        body = response.json()
        self.assertEqual(body["user_message"]["content"], "Streich „Castelo de São Jorge“ am Samstag, 22.05.")
        self.assertIn("Gestrichen: Samstag, 22.05. · Castelo de São Jorge", body["reply"]["content"])
        self.assertEqual(self.items(), [])

    def test_only_the_very_entry_is_meant(self):
        # "Castelo" alone would fit in words; a click names the title exactly.
        reply = self.say(entry={"date": DAY, "title": "Castelo", "start": "14:00"})
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Eintrag, der geändert werden soll.", reply["content"])
        self.assertIsNone(self.castle()["start"])
        reply = self.say(entry={"date": "2027-05-23", "title": self.CASTLE, "start": "14:00"})
        self.assertIn("Eintrag, der geändert werden soll", reply["content"])
        self.assertIsNone(self.castle()["start"])

    def test_wrong_clicks_are_rejected(self):
        before = self.plan()
        wrong = (
            {"date": DAY, "title": self.CASTLE}, {"date": DAY, "title": self.CASTLE, "start": "25:00"},
            {"date": DAY, "title": self.CASTLE, "start": "14:00", "end": "13:00"},
            {"date": DAY, "title": self.CASTLE, "start": "14:00", "remove": True},
            {"date": DAY, "title": self.CASTLE, "remove": "yes"}, {"date": DAY, "title": " ", "start": "14:00"},
            {"date": "x", "title": self.CASTLE, "start": "14:00"}, {"title": self.CASTLE, "start": "14:00"},
            {"date": DAY, "title": self.CASTLE, "start": "14:00", "kind": "sight"}, "14:00",
        )
        for clicked in wrong:
            with self.subTest(clicked=clicked):
                response = self.post(entry=clicked)
                self.assertEqual(response.status_code, 400)
                self.assertIn("entry", response.json()["error"]["fields"]["fields"])
        self.assertEqual(self.post("um 14", entry={"date": DAY, "title": self.CASTLE, "start": "14:00"}).status_code, 400)
        self.assertEqual(self.plan(), before)


@override_settings(LLM_PROVIDER="offline")
class WaysInThePlanTests(Conversation):
    def test_the_plan_carries_every_way_that_has_answers_to_choose_from(self):
        plan = self.plan()
        kinds = [choice["kind"] for choice in plan["way_choices"]]
        self.assertEqual(kinds, ["access", "egress", "return_access", "return_egress"])
        for choice in plan["way_choices"]:
            self.assertEqual(len([option for option in choice["options"] if option["chosen"]]), 1)
            self.assertEqual(len(choice["options"]), len(plan["options"][choice["kind"]]))
        # A click changes what is marked as planned, at once.
        self.say(way_choices={"access": "mode:taxi"})
        access = self.plan()["way_choices"][0]
        self.assertEqual([option["key"] for option in access["options"] if option["chosen"]], ["mode:taxi"])


@override_settings(LLM_PROVIDER="offline", MCP_SERVER_URL="http://mcp.test/mcp", AGENT_MODE="auto")
class LedByTheLlmTests(Conversation):
    """The same with a model that leads the conversation: what it is told, and what it may ask."""

    days_at_hotel = False

    def setUp(self):
        super().setUp()
        patcher = patch("agent.main_agent.McpToolBox", return_value=FakeToolBox())
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("agent.main_agent.logger", "agent.conversation.logger"):
            quiet = patch(name)
            quiet.start()
            self.addCleanup(quiet.stop)
        self.say(CONFERENCE)

    def turn(self, text, *responses, **fields):
        llm = FakeLLM(list(responses), tools=True)
        with patch("planning.views.get_llm_client", return_value=llm):
            response = self.post(text, **fields)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["reply"], llm

    def situation(self, llm, call=-1):
        return json.loads(llm.calls[call]["system"].split("Situation: ", 1)[1])

    def day(self, situation):
        return next(day for day in situation["days_of_the_stay"] if day["date"] == DAY)

    def test_the_model_is_told_what_is_open_and_may_ask_once(self):
        reply, llm = self.turn(
            "Danke", extraction(intent="smalltalk"),
            answer("Gern.", "Startest du am Samstag an der Unterkunft und gehst danach dorthin zurück?", "day_ends"),
        )
        situation = self.situation(llm)
        self.assertEqual((self.day(situation)["starts_at_accommodation"], self.day(situation)["ends_at_accommodation"]),
                         (False, False))
        point = next(point for point in situation["open_points"] if point["topic"] == "day_ends")
        self.assertTrue(point["optional"])
        self.assertIn(DAY, point["what"])
        self.assertTrue(reply["content"].endswith("dorthin zurück?"))

        # "ja" is read against that question, and both ends are set.
        reply, llm = self.turn(
            "ja", extraction(day_start="stay", day_end="stay", plan_date=DAY),
            answer("Dann sind beide Wege geplant."),
        )
        self.assertIn("Asked field: day_start", llm.calls[0]["system"])
        self.assertIn("Tagesablauf am Samstag, 22.05.: Du startest an der Unterkunft und gehst danach dorthin zurück.",
                      reply["content"])
        self.assertIn("Wege am Samstag, 22.05.: 2 Wege geplant", reply["content"])
        situation = self.situation(llm)
        self.assertEqual((self.day(situation)["starts_at_accommodation"], self.day(situation)["ends_at_accommodation"]),
                         (True, True))
        self.assertNotIn("day_ends", [point["topic"] for point in situation["open_points"]])
        self.assertIn("start and end of the day noted", situation["this_turn"]["done_by_the_code"])

    def test_a_click_reaches_the_model_in_words(self):
        reply, llm = self.turn(
            None, answer("Alles klar, du startest an der Unterkunft.", "Gehst du danach auch dorthin zurück?", "day_ends"),
            day_ends={"date": DAY, "start": "stay"},
        )
        # No reading step for a click: the one call is the reply.
        self.assertEqual(len(llm.calls), 1)
        self.assertEqual(llm.calls[0]["messages"][-1].content, "Am Samstag, 22.05. starte ich an der Unterkunft.")
        self.assertIn("Tagesablauf am Samstag, 22.05.: Du startest an der Unterkunft.", reply["content"])
        self.assertTrue(reply["content"].startswith("Alles klar, du startest an der Unterkunft."))

    def test_an_idea_without_a_time_is_offered_not_demanded(self):
        self.session.refresh_from_db()
        itinerary = load_itinerary(self.session)
        itinerary.add_item({"date": DAY, "start": None, "end": None, "kind": "sight", "title": "Castelo",
                            "place": {"name": "Castelo", "coordinates": {"latitude": 38.713, "longitude": -9.133}}})
        save_itinerary(self.session, itinerary)
        _, llm = self.turn("Danke", extraction(intent="smalltalk"), answer("Gern."))
        point = next(point for point in self.situation(llm)["open_points"] if point["topic"] == "time")
        self.assertTrue(point["optional"])
        self.assertIn("Castelo (2027-05-22)", point["what"])

    def test_a_declined_topic_is_not_an_open_point_any_more(self):
        self.session.topic_notes = {"day_ends": "declined", "entry_times": "declined"}
        self.session.save(update_fields=["topic_notes"])
        _, llm = self.turn("Danke", extraction(intent="smalltalk"), answer("Gern."))
        self.assertEqual(
            [point["topic"] for point in self.situation(llm)["open_points"] if point["topic"] in ("day_ends", "time")],
            [],
        )


class AtStayTests(SimpleTestCase):
    """planning/itinerary.py: `at_stay` and what the planner is asked for."""

    def itinerary(self, hotel=True) -> Itinerary:
        itinerary = Itinerary()
        itinerary.choose_main(example("response_round_trip.json")["journeys"][0])
        if hotel:
            itinerary.set_place("accommodation", "Rua Augusta 10", dict(LISBON, source="dummy"))
        return itinerary

    def item(self, date, start="10:00", end="11:30"):
        return {"date": date, "start": start, "end": end, "kind": "sight", "title": "Ort",
                "place": {"name": "Ort", "coordinates": {"latitude": 38.73, "longitude": -9.14}}}

    def test_only_what_the_user_said_and_the_two_fixed_days(self):
        itinerary = self.itinerary()
        self.assertEqual(itinerary.stay(), ("2027-05-20", "2027-05-27"))
        ends = {date: (itinerary.at_stay(date, "start"), itinerary.at_stay(date, "end"))
                for date in ("2027-05-20", "2027-05-22", "2027-05-27")}
        self.assertEqual(ends, {"2027-05-20": (True, False), "2027-05-22": (False, False), "2027-05-27": (False, True)})
        itinerary.set_day_end("2027-05-22", "end", "stay")
        self.assertEqual((itinerary.at_stay("2027-05-22", "start"), itinerary.at_stay("2027-05-22", "end")), (False, True))
        # "Open" also takes back what would otherwise go without saying.
        itinerary.set_day_end("2027-05-20", "start", "open")
        self.assertFalse(itinerary.at_stay("2027-05-20", "start"))

    def test_without_an_accommodation_no_day_starts_or_ends_there(self):
        itinerary = self.itinerary(hotel=False)
        itinerary.set_day_end("2027-05-22", "start", "stay")
        self.assertFalse(itinerary.at_stay("2027-05-22", "start"))
        self.assertFalse(itinerary.at_stay("2027-05-20", "start"))
        # It counts again as soon as the accommodation is known.
        itinerary.set_place("accommodation", "Rua Augusta 10", dict(LISBON, source="dummy"))
        self.assertTrue(itinerary.at_stay("2027-05-22", "start"))

    def test_the_jobs_follow_what_is_said(self):
        itinerary = self.itinerary()
        itinerary.add_item(self.item("2027-05-22"))
        self.assertEqual(day_ways.jobs(itinerary, "2027-05-22"), [])
        itinerary.set_day_end("2027-05-22", "end", "stay")
        [job] = day_ways.jobs(itinerary, "2027-05-22")
        self.assertEqual((job["origin"]["label"], job["destination"]["label"], job["position"]), ("Ort", "Unterkunft", None))
        # The day of the flight home ends at the accommodation without a word.
        itinerary.add_item(self.item("2027-05-27", "01:00", "02:00"))
        [job] = day_ways.jobs(itinerary, "2027-05-27")
        self.assertEqual(job["destination"]["label"], "Unterkunft")

    def test_an_entry_next_to_the_accommodation_needs_no_way(self):
        itinerary = self.itinerary()
        next_to = {"latitude": LISBON["latitude"] + 0.0002, "longitude": LISBON["longitude"]}
        itinerary.add_item({"date": "2027-05-22", "start": "20:00", "end": "21:30", "kind": "restaurant",
                            "title": "Nebenan", "place": {"name": "Nebenan", "coordinates": next_to}})
        # Nothing is said about the day: nothing to explain.
        self.assertEqual(day_ways.next_door(itinerary, "2027-05-22"), [])
        itinerary.set_day_end("2027-05-22", "end", "stay")
        self.assertEqual(day_ways.jobs(itinerary, "2027-05-22"), [])
        self.assertEqual(day_ways.next_door(itinerary, "2027-05-22"), ["Nebenan"])
        # One entry is the start and the end of its day: it is named once.
        itinerary.set_day_end("2027-05-22", "start", "stay")
        self.assertEqual(day_ways.next_door(itinerary, "2027-05-22"), ["Nebenan"])
        # A place further away is not next door.
        itinerary.add_item(self.item("2027-05-23"))
        itinerary.set_day_end("2027-05-23", "end", "stay")
        self.assertEqual(day_ways.next_door(itinerary, "2027-05-23"), [])
        self.assertEqual(day_ways.next_door(self.itinerary(hotel=False), "2027-05-22"), [])

    def test_saying_it_drops_the_ways_of_that_day_only(self):
        itinerary = self.itinerary()
        itinerary.day_ways = {"2027-05-22": [{"kind": "day"}], "2027-05-23": [{"kind": "day"}]}
        itinerary.set_day_end("2027-05-22", "start", "stay")
        self.assertEqual(sorted(itinerary.day_ways), ["2027-05-23"])

    def test_the_api_lists_the_ends_of_days_with_entries(self):
        itinerary = self.itinerary()
        itinerary.add_item(self.item("2027-05-20", "16:00", "17:00"))
        itinerary.add_item(self.item("2027-05-23"))
        self.assertEqual(itinerary.to_dict()["day_ends"], {
            "2027-05-20": {"start": "stay", "end": "open"}, "2027-05-23": {"start": "open", "end": "open"},
        })


class StorageTests(TestCase):
    def test_what_is_said_about_a_day_is_stored_and_cleaned(self):
        session = PlanningSession.objects.create(title="Trip")
        itinerary = Itinerary()
        itinerary.set_day_end("2027-05-22", "start", "stay")
        itinerary.set_day_end("2027-05-22", "end", "open")
        save_itinerary(session, itinerary)
        session.refresh_from_db()
        self.assertEqual(session.day_ends, {"2027-05-22": {"start": "stay", "end": "open"}})
        # Anything else in the column is ignored.
        session.day_ends = {"2027-05-22": {"start": "stay", "middle": "park", "end": "hotel"}, "2027-05-23": "stay"}
        session.save()
        self.assertEqual(load_itinerary(session).day_ends, {"2027-05-22": {"start": "stay"}})


class ClickReadingTests(SimpleTestCase):
    def test_end_answers(self):
        self.assertEqual(day_plan.end_answers({"date": DAY, "start": "stay", "end": "open"}),
                         {"plan_date": DAY, "day_start": "stay", "day_end": "open"})
        for wrong in (None, {}, {"date": DAY}, {"date": DAY, "start": True}, {"date": "22.05.", "start": "stay"}):
            self.assertIsNone(day_plan.end_answers(wrong))

    def test_entry_answers(self):
        self.assertEqual(
            day_plan.entry_answers({"date": DAY, "title": " Castelo ", "start": "9:05"}),
            {"plan_date": DAY, "edit_target": "Castelo", "exact_target": True, "edit_action": "move", "plan_time": "09:05"},
        )
        self.assertEqual(
            day_plan.entry_answers({"date": DAY, "title": "Castelo", "remove": True}),
            {"plan_date": DAY, "edit_target": "Castelo", "exact_target": True, "edit_action": "remove"},
        )
        self.assertIsNone(day_plan.entry_answers({"date": DAY, "title": "Castelo", "remove": False}))

    def test_a_click_in_words(self):
        words = {
            ("stay", None): "Am Samstag, 22.05. starte ich an der Unterkunft.",
            (None, "stay"): "Am Samstag, 22.05. gehe ich danach zurück zur Unterkunft.",
            ("stay", "stay"): "Am Samstag, 22.05. starte ich an der Unterkunft und gehe danach dorthin zurück.",
            ("open", None): "Am Samstag, 22.05. ist offen, wo ich starte.",
            ("open", "open"): "Am Samstag, 22.05. ist offen, wo ich starte und wohin ich danach gehe.",
        }
        for (start, end), text in words.items():
            clicked = {"date": DAY, **({"start": start} if start else {}), **({"end": end} if end else {})}
            self.assertEqual(day_plan.click_text(day_plan.end_answers(clicked)), text)


class TextTests(SimpleTestCase):
    def test_the_ends_of_a_day(self):
        self.assertEqual(texts.day_ends(DAY, "stay", None), "Tagesablauf am Samstag, 22.05.: Du startest an der Unterkunft.")
        self.assertEqual(texts.day_ends(DAY, "open", "stay"),
                         "Tagesablauf am Samstag, 22.05.: Wo du startest, ist wieder offen. Danach geht es zurück zur Unterkunft.")

    def test_what_is_open_is_only_said_where_it_matters(self):
        said = {"stay_known": True, "open_start": True, "open_end": True}
        # No entry with a time: there is no way to speak of yet.
        self.assertIsNone(texts.day_ways(DAY, [], [{"title": "Castelo"}], timed=0, **said))
        self.assertIsNone(texts.day_ways(DAY, [], [], timed=1, stay_known=True))
        self.assertIsNone(texts.day_ways(DAY, [], [], timed=1, stay_known=False, open_start=True, open_end=True))
        self.assertEqual(texts.day_ways(DAY, [], [], timed=1, **said),
                         f"Wege am Samstag, 22.05.: noch keiner geplant\n{OPEN_BOTH}")

    def test_an_entry_next_to_the_accommodation_is_named(self):
        near = "   Ohne Weg: „Nebenan“ liegt direkt bei deiner Unterkunft."
        self.assertEqual(texts.day_ways(DAY, [], [], timed=1, stay_known=True, next_door=["Nebenan"]),
                         f"Wege am Samstag, 22.05.: keiner nötig\n{near}")
        open_end = "   Offen: ob du danach zur Unterkunft zurückgehst."
        self.assertEqual(
            texts.day_ways(DAY, [], [], timed=1, stay_known=True, open_end=True, next_door=["Nebenan"]),
            f"Wege am Samstag, 22.05.: noch keiner geplant\n{near}\n{open_end}")
        two = texts.day_ways(DAY, [], [], timed=2, stay_known=True, next_door=["Nebenan", "Gegenüber"])
        self.assertIn("„Nebenan“ und „Gegenüber“ liegen direkt bei deiner Unterkunft.", two)


class ReadingTests(SimpleTestCase):
    """llm/offline.py: the sentences about the ends of a day."""

    def ends(self, text, asked=None):
        found = extract(text, asked=asked)
        return found["day_start"], found["day_end"]

    def test_start_end_and_both(self):
        self.assertEqual(self.ends("Am Dienstag starte ich am Hotel"), ("stay", None))
        self.assertEqual(self.ends("Ich gehe vom Hotel aus hin"), ("stay", None))
        self.assertEqual(self.ends("Danach zurück zur Unterkunft"), (None, "stay"))
        self.assertEqual(self.ends("abends wieder ins Hotel"), (None, "stay"))
        self.assertEqual(self.ends("Hin und zurück vom Hotel"), ("stay", "stay"))
        self.assertEqual(self.ends("Ich starte an der Unterkunft und gehe danach dorthin zurück"), ("stay", "stay"))

    def test_what_is_something_else(self):
        for text in ("Mein Hotel ist in der Rua Augusta 10 in Lissabon", "Zurück zum Flughafen lieber mit dem Taxi",
                     "Welche Restaurants gibt es in der Nähe vom Hotel?", "Unterkunft suchen", "Danke!"):
            with self.subTest(text=text):
                self.assertEqual(self.ends(text), (None, None))
        # While the agent asks for an address, "ich starte am Hotel Adlon" is an answer to that.
        self.assertEqual(self.ends("Ich starte am Hotel Adlon", asked="home_address"), (None, None))

    def test_no_address_and_no_means_of_transport_come_with_it(self):
        found = extract("Danach gehe ich zurück zur Unterkunft")
        self.assertEqual(
            [found[name] for name in ("home_address", "accommodation_address", "return_access_mode", "egress_mode")],
            [None, None, None, None],
        )
