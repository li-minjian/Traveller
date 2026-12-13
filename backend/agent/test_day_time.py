"""Tests for the question "at what time?" and its answer.

An entry without a time is asked about, and the next message may answer with
just "10 Uhr". These tests always play both halves: the question and the
answer. They also cover what the agent says when a time belongs to nothing,
so that it never confirms something it did not do.

No LLM and no Journey Planner unless a test says so: the rule-based
OfflineLLM reads the messages, the planner is the stub of the day-way tests.
"""

from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from agent import day_plan, prompts, texts
from agent.main_agent import handle_message
from agent.test_day_ways import HOME, HOTEL, Conversation, TripPlanner
from agent.tests import TODAY, example, extraction, round_state
from llm import FakeLLM
from llm.offline import extract
from planning.itinerary import Itinerary, load_itinerary, save_itinerary
from planning.models import PlanningSession

SIGHTS = "Was kann ich mir am 22.05.2027 ansehen?"


@override_settings(LLM_PROVIDER="offline")
class TimeAnswerTests(Conversation):
    def entry(self, title):
        return next(item for item in self.items() if item["title"] == title)

    def test_the_question_names_the_entry_and_a_bare_time_answers_it(self):
        self.say(SIGHTS)
        reply = self.say("Nummer 1")
        self.assertTrue(reply["content"].endswith(
            "Um wie viel Uhr möchtest du bei „Castelo de São Jorge“ sein? Dann trage ich die Uhrzeit ein "
            "und plane den Weg dorthin."
        ))
        self.assertIsNone(self.entry("Castelo de São Jorge")["start"])
        # Nothing to list yet: no block about ways that do not exist.
        self.assertNotIn("Wege am", reply["content"])

        self.planner.ways.clear()
        reply = self.say("10 uhr")
        castle = self.entry("Castelo de São Jorge")
        self.assertEqual((castle["start"], castle["end"], castle["date"]), ("10:00", "11:30", "2027-05-22"))
        self.assertIn("Eingetragen: Samstag, 22.05., 10:00–11:30 Uhr · Castelo de São Jorge", reply["content"])
        # With a time there is a way there and a way back.
        self.assertIn("Wege am Samstag, 22.05.: 2 Wege geplant", reply["content"])
        self.assertEqual([way["arrive_by"] or way["depart_after"] for way in self.planner.short_ways()],
                         ["2027-05-22T10:00:00+01:00", "2027-05-22T11:30:00+01:00"])
        self.assertEqual(len(self.ways("2027-05-22")), 2)
        # The place and what is known about it are kept.
        self.assertEqual(castle["place"]["id"], "osm-W102")
        self.assertEqual(len(self.items()), 1)
        # Nothing else was touched: no search, no address, no number of people.
        self.assertEqual(len(self.planner.requests), 1)
        self.assertNotIn("Diese Angabe konnte ich nicht übernehmen", reply["content"])

    def test_other_ways_to_say_a_time(self):
        for said, start in (("um 14:30", "14:30"), ("Gegen 9", "09:00"), ("16.15 Uhr", "16:15"), ("11", "11:00")):
            with self.subTest(said=said):
                self.say(f"Mach den 22.05.2027 wieder leer") if self.items() else None
                self.say(SIGHTS)
                self.say("Nummer 1")
                self.say(said)
                self.assertEqual(self.entry("Castelo de São Jorge")["start"], start)

    def test_two_entries_without_a_time_are_asked_about_one_after_the_other(self):
        # The case from the browser: two sights picked without a time, then "10 uhr".
        self.say(SIGHTS)
        self.say("Nummer 1")
        self.say(SIGHTS)
        reply = self.say("Nummer 2")
        self.assertTrue(reply["content"].endswith(texts.day_ask_time("Miradouro de Santa Luzia")))

        reply = self.say("10 uhr")
        # The time goes to the entry the question was about, the one picked last …
        self.assertEqual(self.entry("Miradouro de Santa Luzia")["start"], "10:00")
        self.assertIsNone(self.entry("Castelo de São Jorge")["start"])
        self.assertIn("Eingetragen: Samstag, 22.05., 10:00–11:30 Uhr · Miradouro de Santa Luzia", reply["content"])
        # … and the agent goes on to the other one instead of dropping it.
        self.assertTrue(reply["content"].endswith(texts.day_ask_time("Castelo de São Jorge")))
        self.assertIn("Ohne Uhrzeit oder Ort plane ich keinen Weg: Castelo de São Jorge.", reply["content"])

        reply = self.say("14 Uhr")
        self.assertEqual(self.entry("Castelo de São Jorge")["start"], "14:00")
        self.assertEqual([item["title"] for item in self.items()],
                         ["Miradouro de Santa Luzia", "Castelo de São Jorge"])
        self.assertIn("Wege am Samstag, 22.05.: 3 Wege geplant", reply["content"])
        # Everything has a time: no further question.
        self.assertFalse(reply["content"].rstrip().endswith("?"))
        self.assertNotIn("Um wie viel Uhr", reply["content"])

    def test_a_time_span_sets_start_and_end(self):
        self.say(SIGHTS)
        self.say("Nummer 1")
        self.say("von 10 bis 13 Uhr")
        castle = self.entry("Castelo de São Jorge")
        self.assertEqual((castle["start"], castle["end"]), ("10:00", "13:00"))

    def test_an_appointment_without_a_time_is_asked_about_too(self):
        # The offline stand-in needs "von … bis" to see an appointment; the real LLM reads
        # "am 23. habe ich ein Treffen im Kongresszentrum" as one. The step is driven directly.
        self.session.refresh_from_db()
        itinerary = load_itinerary(self.session)
        step = self.advance(itinerary, {"appointment": "Treffen", "plan_date": "2027-05-23",
                                        "appointment_place": "Kongresszentrum"})
        self.assertEqual(step.closing, texts.day_ask_time("Treffen"))
        self.assertEqual(itinerary.awaiting_time, {"date": "2027-05-23", "title": "Treffen"})
        step = self.advance(itinerary, {"plan_time": "15:00"}, awaiting=itinerary.awaiting_time)
        meeting = itinerary.day_items("2027-05-23")[0]
        # An appointment of the user's own gets no guessed end.
        self.assertEqual((meeting["start"], meeting["end"]), ("15:00", None))
        self.assertEqual(step.done, ["time set"])

    def advance(self, itinerary, answers, awaiting=None):
        from planning.trip_state import load_trip_state

        return day_plan.advance(itinerary, day_plan.extras(answers), state=load_trip_state(self.session),
                                planner=self.planner, awaiting=awaiting)

    def test_the_question_is_open_for_one_message_only(self):
        self.say(SIGHTS)
        self.say("Nummer 1")
        self.say("Danke!")
        reply = self.say("10 uhr")
        # The agent did not ask any more, so "10 uhr" is not the answer to anything.
        self.assertIsNone(self.entry("Castelo de São Jorge")["start"])
        self.assertNotIn("Eingetragen", reply["content"])

    def test_a_list_shown_in_the_same_turn_keeps_its_own_closing(self):
        # A pick without a time together with a new list: the list is what the user looks at.
        self.say(SIGHTS)
        self.session.refresh_from_db()
        itinerary = load_itinerary(self.session)
        suggestions = self.session.messages.filter(suggestions__isnull=False).last().suggestions
        step = day_plan.advance(
            itinerary, {"picked_place": 1, "suggest_kind": "restaurants", "plan_date": "2027-05-22"},
            state=self.state(), planner=self.planner, suggestions=suggestions,
        )
        self.assertEqual(step.closing, texts.PLACE_LIST_CLOSING["restaurants"])
        self.assertIsNone(itinerary.awaiting_time)

    def state(self):
        from planning.trip_state import load_trip_state

        return load_trip_state(self.session)

    def test_a_pick_with_a_time_asks_nothing(self):
        self.say(SIGHTS)
        reply = self.say("Nummer 1 um 10 Uhr")
        self.assertNotIn("Um wie viel Uhr", reply["content"])
        self.session.refresh_from_db()
        self.assertIsNone(self.session.awaiting_time)

    def test_a_removed_entry_is_no_longer_waiting(self):
        self.say(SIGHTS)
        self.say("Nummer 1")
        self.session.refresh_from_db()
        itinerary = load_itinerary(self.session)
        awaiting = itinerary.awaiting_time
        itinerary.remove_item(itinerary.items[0])
        step = day_plan.advance(itinerary, {"plan_time": "10:00"}, state=self.state(), planner=self.planner,
                                awaiting=awaiting)
        self.assertIn("no longer waiting", step.problems["plan_time"])
        self.assertEqual(itinerary.items, [])

    def test_a_time_on_the_day_of_arrival_before_the_arrival_warns(self):
        self.say("Was kann ich mir am 20.05.2027 ansehen?")
        self.say("Nummer 1")
        reply = self.say("9 uhr")
        self.assertIn("Achtung: Du bist an dem Tag erst gegen 14:35 Uhr in der Unterkunft.", reply["content"])
        self.assertEqual(self.entry("Castelo de São Jorge")["start"], "09:00")


@override_settings(LLM_PROVIDER="offline")
class TimeAnswerBeforeTheAddressesTests(Conversation):
    """The agent still waits for the address to start from: "10 uhr" must not be taken for it."""

    with_hotel = False

    def test_a_time_is_not_an_address_and_does_not_restart_the_door_questions(self):
        self.say(SIGHTS)
        self.say("Nummer 1")
        geocodes = len(self.planner.geocodes)
        reply = self.say("10 uhr")
        [castle] = self.items()
        self.assertEqual(castle["start"], "10:00")
        self.assertIn("Eingetragen: Samstag, 22.05., 10:00–11:30 Uhr · Castelo de São Jorge", reply["content"])
        # No address was looked up, and none is stored.
        self.assertEqual(len(self.planner.geocodes), geocodes)
        plan = self.plan()
        self.assertEqual(plan["places"], {"home": None, "accommodation": None})
        # The answer is about the day, not about where the user starts.
        self.assertNotIn("Von wo startest du", reply["content"])

    def test_the_address_question_comes_back_afterwards(self):
        self.say(SIGHTS)
        self.say("Nummer 1")
        self.say("10 uhr")
        reply = self.say(HOME)
        self.assertIn("Start: Florastraße 10, 13187 Berlin", reply["content"])
        reply = self.say(HOTEL)
        # With the accommodation known, the day gets its ways from and to it.
        self.assertIn(texts.DAY_WAYS_REPLANNED, reply["content"])
        self.assertEqual(len(self.ways("2027-05-22")), 2)


@override_settings(LLM_PROVIDER="offline")
class StrayTimeTests(Conversation):
    """A time that belongs to nothing is not stored, and the user is told so."""

    def test_a_time_without_a_question_is_reported_not_swallowed(self):
        self.say(SIGHTS)
        self.say("Nummer 1")
        self.say("Danke!")
        self.session.refresh_from_db()
        llm = FakeLLM([extraction(plan_time="10:00", intent="other"), "Wofür ist die Uhrzeit gedacht?"])
        with patch("planning.views.get_llm_client", return_value=llm):
            response = self.post("10 uhr")
        self.assertEqual(response.status_code, 201)
        instruction = llm.calls[-1]["messages"][-1].content
        # The LLM is told that the time was not used, with the reason …
        self.assertIn('"plan_time": "The time 10:00 was not stored', instruction)
        # … and the reply it would give without an LLM says so too.
        self.assertTrue(llm.calls[-1]["fallback"].startswith("Diese Angabe konnte ich nicht übernehmen: Uhrzeit."))
        self.assertIsNone(self.items()[0]["start"])

    def test_a_question_only_reply_forbids_a_confirmation(self):
        # With the real LLM, "Ich habe 10:00 Uhr notiert" came back although nothing was stored.
        llm = FakeLLM([extraction(intent="smalltalk"), "Gern geschehen!"])
        with patch("planning.views.get_llm_client", return_value=llm):
            self.post("Danke!")
        instruction = llm.calls[-1]["messages"][-1].content
        self.assertIn("Nothing from the latest message was stored, planned or changed", instruction)

    def test_a_reply_that_did_something_does_not_carry_that_note(self):
        self.say(SIGHTS)
        llm = FakeLLM([extraction(picked_place=1, plan_time="10:00"), "Gern, das steht jetzt im Plan:"])
        with patch("planning.views.get_llm_client", return_value=llm):
            self.post("Nummer 1 um 10 Uhr")
        instruction = llm.calls[-1]["messages"][-1].content
        self.assertNotIn("Nothing from the latest message was stored", instruction)
        self.assertIn("place added to the day", instruction)

    def test_the_system_prompt_forbids_claims_about_things_not_done(self):
        system = prompts.reply_system(state={})
        self.assertIn("Never say that you noted, saved, entered, booked, planned or changed something", system)


@override_settings(LLM_PROVIDER="offline")
class DayInTalkTests(Conversation):
    """The next message is about the day the agent just talked about, not the one open in the plan."""

    def two_days(self):
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.say("Nummer 1 um 19 Uhr")
        self.say("Welche Restaurants gibt es am 23.05.2027?")
        self.say("Nummer 2 um 20 Uhr")
        self.say("Was kann ich mir am 23.05.2027 ansehen?")
        self.say("Nummer 1 um 10 Uhr")
        self.say("Danke!")

    def titles(self, date):
        return [item["title"] for item in self.items() if item["date"] == date]

    def test_a_number_counts_in_the_day_that_was_just_shown(self):
        self.two_days()
        # The plan has Sunday open; the user asks to see Saturday and removes its first entry.
        reply = self.say("Zeig mir den 22.05.2027", selected_day="2027-05-23")
        self.assertIn("Dein Plan für Samstag, 22.05.:\n1. Aqui há Peixe", reply["content"])
        reply = self.say("Streich Nummer 1", selected_day="2027-05-23")
        self.assertIn("Gestrichen: Samstag, 22.05., 19:00–20:30 Uhr · Aqui há Peixe", reply["content"])
        self.assertEqual(self.titles("2027-05-22"), [])
        # Sunday, the day open in the plan, is untouched.
        self.assertEqual(self.titles("2027-05-23"), ["Castelo de São Jorge", "la vita e bella"])

    def test_a_wish_without_a_day_follows_the_day_just_talked_about(self):
        self.two_days()
        self.say("Zeig mir den 22.05.2027", selected_day="2027-05-23")
        reply = self.say("Was kann ich mir ansehen?", selected_day="2027-05-23")
        self.assertEqual(reply["suggestions"]["date"], "2027-05-22")

    def test_after_one_message_the_day_open_in_the_plan_counts_again(self):
        self.two_days()
        self.say("Zeig mir den 22.05.2027", selected_day="2027-05-23")
        self.say("Danke!", selected_day="2027-05-23")
        reply = self.say("Streich Nummer 1", selected_day="2027-05-23")
        self.assertIn("Gestrichen: Sonntag, 23.05., 10:00–11:30 Uhr · Castelo de São Jorge", reply["content"])
        self.assertEqual(self.titles("2027-05-22"), ["Aqui há Peixe"])

    def test_a_day_named_in_the_message_always_wins(self):
        self.two_days()
        self.say("Zeig mir den 22.05.2027", selected_day="2027-05-23")
        self.say("Streich Nummer 2 am 23.05.2027", selected_day="2027-05-23")
        self.assertEqual(self.titles("2027-05-23"), ["Castelo de São Jorge"])
        self.assertEqual(self.titles("2027-05-22"), ["Aqui há Peixe"])

    def test_a_move_between_two_days_leaves_no_single_day_to_talk_about(self):
        self.two_days()
        self.say("Verschieb das Castelo auf den 24.05.2027", selected_day="2027-05-23")
        self.session.refresh_from_db()
        self.assertEqual(self.session.talk_day, "")

    def test_the_day_is_stored_between_two_requests(self):
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.session.refresh_from_db()
        self.assertEqual(self.session.talk_day, "2027-05-22")
        self.assertEqual(load_itinerary(self.session).talk_day, "2027-05-22")


class AskedFieldTests(SimpleTestCase):
    """The LLM is told that the open question is the one for a time."""

    def turn(self, awaiting, text="10 uhr"):
        itinerary = Itinerary()
        itinerary.choose_main(example("response_round_trip.json")["journeys"][0])
        itinerary.add_item({"date": "2027-05-22", "start": None, "end": None, "kind": "sight",
                            "title": "Castelo", "place": {"id": "c", "name": "Castelo"}})
        itinerary.awaiting_time = awaiting
        llm = FakeLLM([extraction(plan_time="10:00"), "Eingetragen:"])
        with patch("llm.base.logger"):
            result = handle_message(
                round_state(), text, history=[], llm=llm, planner=TripPlanner(), today=TODAY,
                searched_before=True, itinerary=itinerary,
                journeys=example("response_round_trip.json")["journeys"],
            )
        return itinerary, llm, result

    def test_the_asked_field_is_plan_time_while_the_question_is_open(self):
        itinerary, llm, result = self.turn({"date": "2027-05-22", "title": "Castelo"})
        self.assertIn("Asked field: plan_time", llm.calls[0]["system"])
        self.assertEqual(itinerary.items[0]["start"], "10:00")
        self.assertIn("Eingetragen: Samstag, 22.05., 10:00–11:30 Uhr · Castelo", result.reply)
        # Answered: the question is closed.
        self.assertIsNone(itinerary.awaiting_time)

    def test_without_an_open_question_the_asked_field_is_the_next_door_question(self):
        itinerary, llm, result = self.turn(None)
        self.assertIn("Asked field: home_address", llm.calls[0]["system"])
        self.assertIsNone(itinerary.items[0]["start"])
        self.assertIn("plan_time", result.rejected)

    def test_the_prompt_explains_the_asked_field(self):
        system = prompts.extraction_system(today=TODAY, state={}, asked="plan_time")
        self.assertIn("When the asked field is plan_time", system)


class AwaitingStorageTests(TestCase):
    def test_the_open_question_survives_between_two_requests(self):
        session = PlanningSession.objects.create(title="Trip")
        itinerary = Itinerary()
        itinerary.awaiting_time = {"date": "2027-05-22", "title": "Castelo"}
        save_itinerary(session, itinerary)
        loaded = load_itinerary(PlanningSession.objects.get(pk=session.pk))
        self.assertEqual(loaded.awaiting_time, {"date": "2027-05-22", "title": "Castelo"})
        loaded.awaiting_time = None
        save_itinerary(session, loaded)
        self.assertIsNone(load_itinerary(PlanningSession.objects.get(pk=session.pk)).awaiting_time)

    def test_a_broken_value_is_ignored(self):
        session = PlanningSession.objects.create(title="Trip", awaiting_time={"title": "nur ein Titel"})
        self.assertIsNone(load_itinerary(session).awaiting_time)


class TimeReadingTests(SimpleTestCase):
    """llm/offline.py: a bare time when a time was asked for."""

    def read(self, text, asked="plan_time"):
        data = extract(text, asked=asked)
        return day_plan.extras(data), data

    def test_bare_times(self):
        for text, clock in (("10 uhr", "10:00"), ("10 Uhr.", "10:00"), ("um 9", "09:00"), ("14:30", "14:30"),
                            ("gegen 18.45 Uhr", "18:45"), ("8", "08:00"), ("23h", "23:00")):
            with self.subTest(text=text):
                found, data = self.read(text)
                self.assertEqual(found, {"plan_time": clock})
                self.assertEqual((data["travelers"], data["home_address"], data["selected_option"]),
                                 (None, None, None))

    def test_what_is_no_time(self):
        for text in ("25 uhr", "Danke!", "Florastraße 10", "10 Leute"):
            with self.subTest(text=text):
                self.assertNotIn("plan_time", self.read(text)[0])

    def test_a_number_is_only_a_time_when_a_time_was_asked_for(self):
        self.assertNotIn("plan_time", self.read("10", asked="travelers")[0])
        self.assertEqual(extract("10", asked="travelers")["travelers"], 10)
        self.assertNotIn("plan_time", self.read("10 uhr", asked="home_address")[0])

    def test_other_wishes_still_win(self):
        found, _ = self.read("Streich das Castelo")
        self.assertEqual(found, {"edit_action": "remove", "edit_target": "Castelo"})
        found, _ = self.read("Welche Restaurants gibt es um 19 Uhr?")
        self.assertEqual((found["suggest_kind"], found["plan_time"]), ("restaurants", "19:00"))
