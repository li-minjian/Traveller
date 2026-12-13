"""Tests for changing the plan of a day through the chat, and for the day the
user has open in the plan (`fields.selected_day`).

Nothing is changed by hand in the plan: the user writes what should change
and the agent does it. No LLM and no Journey Planner: the rule-based
OfflineLLM reads the messages, the planner is the stub of the day-way tests.
"""

from django.test import SimpleTestCase, override_settings

from agent import day_plan, texts
from agent.test_day_ways import Conversation, TripPlanner
from agent.tests import example
from llm.offline import extract
from planning.itinerary import Itinerary
from planning.models import DayItem

CONFERENCE = "Am 22.05.2027 habe ich von 10 bis 18 Uhr eine Konferenz im Kongresszentrum"


@override_settings(LLM_PROVIDER="offline")
class EditConversationTests(Conversation):
    def day(self):
        """A conference, a restaurant at 19:00 and a sight without a time on 22.05."""
        self.say(CONFERENCE)
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.say("Nummer 1 um 19 Uhr")
        self.say("Was kann ich mir am 22.05.2027 ansehen?")
        self.say("Nummer 2")
        self.assertEqual(self.titles(), ["Konferenz", "Aqui há Peixe", "Miradouro de Santa Luzia"])

    def titles(self, date=None):
        return [item["title"] for item in self.items() if date is None or item["date"] == date]

    # -- remove ---------------------------------------------------------------

    def test_an_entry_is_removed_by_its_name(self):
        self.day()
        self.planner.ways.clear()
        reply = self.say("Streich das Aqui há Peixe")
        self.assertIn("Gestrichen: Samstag, 22.05., 19:00–20:30 Uhr · Aqui há Peixe", reply["content"])
        self.assertEqual(self.titles(), ["Konferenz", "Miradouro de Santa Luzia"])
        # The ways of the day are planned again without the restaurant.
        self.assertIn("Wege am Samstag, 22.05.: 2 Wege geplant", reply["content"])
        self.assertEqual([(way["from"], way["to"]) for way in self.ways("2027-05-22")],
                         [("Unterkunft", "Kongresszentrum"), ("Kongresszentrum", "Unterkunft")])
        self.assertEqual(len(self.planner.short_ways()), 2)
        self.assertEqual(DayItem.objects.filter(session=self.session).count(), 2)
        # Nothing is searched and no list is shown.
        self.assertIsNone(reply["suggestions"])
        self.assertEqual(len(self.planner.requests), 1)

    def test_an_entry_is_removed_by_what_it_is(self):
        self.day()
        reply = self.say("Streich das Restaurant")
        self.assertIn("Gestrichen: Samstag, 22.05., 19:00–20:30 Uhr · Aqui há Peixe", reply["content"])
        self.assertEqual(self.titles(), ["Konferenz", "Miradouro de Santa Luzia"])

    def test_an_entry_is_removed_by_its_number_on_a_day(self):
        self.day()
        reply = self.say("Streich Nummer 3 am 22.05.2027")
        self.assertIn("Gestrichen: Samstag, 22.05. · Miradouro de Santa Luzia", reply["content"])
        self.assertEqual(self.titles(), ["Konferenz", "Aqui há Peixe"])

    def test_a_name_without_accents_is_found(self):
        self.say("Was kann ich mir am 23.05.2027 ansehen?")
        self.say("Nummer 1 um 10 Uhr")
        self.say("Lösch das Castelo de Sao Jorge")
        self.assertEqual(self.titles(), [])

    def test_the_last_entry_gone_leaves_no_ways(self):
        self.say(CONFERENCE)
        self.assertEqual(len(self.ways("2027-05-22")), 2)
        reply = self.say("Streich die Konferenz")
        self.assertNotIn("Wege am", reply["content"])
        self.assertEqual(self.plan()["day_ways"], {})

    def test_what_is_not_there_cannot_be_removed(self):
        self.day()
        reply = self.say("Streich das Schwimmbad")
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Eintrag, der geändert werden soll.", reply["content"])
        self.assertEqual(len(self.items()), 3)

    def test_with_nothing_planned_the_agent_says_so(self):
        reply = self.say("Streich das Restaurant")
        self.assertIn("Eintrag, der geändert werden soll", reply["content"])
        self.assertEqual(self.items(), [])

    def test_several_fitting_entries_are_asked_about(self):
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.say("Nummer 1 um 19 Uhr")
        self.say("Welche Restaurants gibt es am 23.05.2027?")
        self.say("Nummer 2 um 20 Uhr")
        # Something else in between: no day is being talked about any more.
        self.say("Danke!")
        reply = self.say("Streich das Restaurant")
        self.assertIn("Eintrag, der geändert werden soll", reply["content"])
        self.assertEqual(len(self.items()), 2)
        # With the day, it is clear.
        self.say("Streich das Restaurant am 23.05.2027")
        self.assertEqual(self.titles(), ["Aqui há Peixe"])

    def test_the_day_in_focus_decides_between_several(self):
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.say("Nummer 1 um 19 Uhr")
        self.say("Welche Restaurants gibt es am 23.05.2027?")
        self.say("Nummer 2 um 20 Uhr")
        self.say("Danke!")
        self.say("Streich das Restaurant", selected_day="2027-05-22")
        self.assertEqual(self.titles(), ["la vita e bella"])

    def test_right_after_an_entry_the_one_of_that_day_is_meant(self):
        self.say("Welche Restaurants gibt es am 22.05.2027?")
        self.say("Nummer 1 um 19 Uhr")
        self.say("Welche Restaurants gibt es am 23.05.2027?")
        self.say("Nummer 2 um 20 Uhr")
        # "Das Restaurant" right after adding one on the 23rd is that one, whatever day is open in the plan.
        reply = self.say("Streich das Restaurant", selected_day="2027-05-22")
        self.assertIn("Gestrichen: Sonntag, 23.05., 20:00–21:30 Uhr · la vita e bella", reply["content"])
        self.assertEqual(self.titles(), ["Aqui há Peixe"])

    # -- move -----------------------------------------------------------------

    def test_another_time_keeps_the_length(self):
        self.day()
        self.planner.ways.clear()
        reply = self.say("Verschieb das Restaurant auf 20 Uhr")
        self.assertIn(
            "Verschoben: Aqui há Peixe · jetzt Samstag, 22.05., 20:00–21:30 Uhr "
            "(vorher Samstag, 22.05., 19:00–20:30 Uhr)", reply["content"],
        )
        dinner = next(item for item in self.items() if item["title"] == "Aqui há Peixe")
        self.assertEqual((dinner["start"], dinner["end"], dinner["place"]["id"]), ("20:00", "21:30", "osm-N1"))
        self.assertEqual(len(self.items()), 3)
        asked = self.planner.short_ways()
        self.assertEqual(asked[1]["arrive_by"], "2027-05-22T20:00:00+01:00")
        self.assertIn("   19:48–20:00 Uhr · Kongresszentrum → Aqui há Peixe", reply["content"])

    def test_an_entry_without_a_time_gets_one(self):
        self.day()
        reply = self.say("Verschieb das Miradouro de Santa Luzia auf 8 Uhr")
        # It had no time before: that is an entry with a time now, not a move.
        self.assertIn("Eingetragen: Samstag, 22.05., 08:00–09:30 Uhr · Miradouro de Santa Luzia", reply["content"])
        self.assertNotIn("Verschoben", reply["content"])
        # Now it is the first entry of the day, and has ways.
        self.assertEqual(self.titles(), ["Miradouro de Santa Luzia", "Konferenz", "Aqui há Peixe"])
        self.assertEqual(len(self.ways("2027-05-22")), 4)
        self.assertNotIn("Ohne Uhrzeit", reply["content"])

    def test_another_day_moves_the_entry_and_plans_both_days_again(self):
        self.day()
        self.planner.ways.clear()
        reply = self.say("Verschieb das Restaurant auf den 23.05.2027")
        self.assertIn("jetzt Sonntag, 23.05., 19:00–20:30 Uhr (vorher Samstag, 22.05., 19:00–20:30 Uhr)",
                      reply["content"])
        self.assertEqual(self.titles("2027-05-22"), ["Konferenz", "Miradouro de Santa Luzia"])
        self.assertEqual(self.titles("2027-05-23"), ["Aqui há Peixe"])
        self.assertIn("Wege am Samstag, 22.05.: 2 Wege geplant", reply["content"])
        self.assertIn("Wege am Sonntag, 23.05.: 2 Wege geplant", reply["content"])
        self.assertEqual(len(self.planner.short_ways()), 4)

    def test_another_day_and_another_time_at_once(self):
        self.day()
        self.say("Verschieb das Restaurant auf den 24.05.2027 um 13 Uhr")
        [lunch] = [item for item in self.items() if item["date"] == "2027-05-24"]
        self.assertEqual((lunch["title"], lunch["start"], lunch["end"]), ("Aqui há Peixe", "13:00", "14:30"))

    def test_a_day_outside_the_stay_is_refused(self):
        self.day()
        reply = self.say("Verschieb das Restaurant auf den 02.06.2027")
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Tag.", reply["content"])
        self.assertEqual(self.titles("2027-05-22"), ["Konferenz", "Aqui há Peixe", "Miradouro de Santa Luzia"])

    def test_moving_without_saying_where_is_asked_back(self):
        self.day()
        reply = self.say("Verschieb das Restaurant")
        self.assertIn("Eintrag, der geändert werden soll", reply["content"])
        dinner = next(item for item in self.items() if item["title"] == "Aqui há Peixe")
        self.assertEqual(dinner["start"], "19:00")

    def test_moving_onto_the_day_of_the_flight_home_warns(self):
        self.day()
        reply = self.say("Verschieb das Restaurant auf den 27.05.2027")
        self.assertIn("Achtung: Dein Rückflug geht um 05:45 Uhr", reply["content"])
        self.assertEqual(self.titles("2027-05-27"), ["Aqui há Peixe"])

    # -- a whole day ------------------------------------------------------------

    def test_a_day_is_cleared(self):
        self.day()
        self.say("Was kann ich mir am 23.05.2027 ansehen?")
        self.say("Nummer 1 um 10 Uhr")
        reply = self.say("Mach den 22.05.2027 wieder leer")
        self.assertIn("Gestrichen: Samstag, 22.05. ist wieder leer · 3 Einträge "
                      "(Konferenz, Aqui há Peixe, Miradouro de Santa Luzia)", reply["content"])
        # The other day is untouched.
        self.assertEqual(self.titles(), ["Castelo de São Jorge"])
        self.assertEqual(sorted(self.plan()["day_ways"]), ["2027-05-23"])

    def test_clearing_a_day_needs_a_day(self):
        self.day()
        self.say("Danke!")
        reply = self.say("Mach alles leer")
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Tag.", reply["content"])
        self.assertEqual(len(self.items()), 3)
        # With the day open in the plan, that day is meant.
        self.say("Mach alles leer", selected_day="2027-05-22")
        self.assertEqual(self.items(), [])

    def test_a_day_is_shown_to_work_on_it(self):
        self.day()
        reply = self.say("Zeig mir den 22.05.2027")
        self.assertIn(
            "Dein Plan für Samstag, 22.05.:\n"
            "1. Konferenz (Kongresszentrum) · 10:00–18:00 Uhr\n"
            "2. Aqui há Peixe · 19:00–20:30 Uhr\n"
            "3. Miradouro de Santa Luzia · ohne Uhrzeit",
            reply["content"],
        )
        self.assertIn("Wege am Samstag, 22.05.: 3 Wege geplant", reply["content"])
        self.assertTrue(reply["content"].endswith(texts.DAY_EDIT_HINT))
        # Showing changes nothing and asks the planner nothing new.
        self.planner.ways.clear()
        self.say("Zeig mir den 22.05.2027")
        self.assertEqual((len(self.items()), self.planner.ways), (3, []))

    def test_reworking_the_day_in_focus_shows_it(self):
        self.day()
        reply = self.say("Ich will den Tag noch mal überarbeiten", selected_day="2027-05-22")
        self.assertIn("Dein Plan für Samstag, 22.05.:\n1. Konferenz", reply["content"])
        # Then the change, by the number of that list.
        reply = self.say("Streich Nummer 2", selected_day="2027-05-22")
        self.assertIn("Gestrichen: Samstag, 22.05., 19:00–20:30 Uhr · Aqui há Peixe", reply["content"])

    def test_an_empty_day_says_so(self):
        reply = self.say("Zeig mir den 24.05.2027")
        self.assertIn("Am Montag, 24.05. ist noch nichts geplant.", reply["content"])

    # -- the day in focus -------------------------------------------------------

    def test_a_wish_without_a_day_is_about_the_day_in_focus(self):
        reply = self.say("Welche Restaurants gibt es?", selected_day="2027-05-24")
        self.assertEqual(reply["suggestions"]["date"], "2027-05-24")
        self.assertIn("Restaurants am Montag, 24.05.", reply["content"])
        reply = self.say("Nummer 1 um 19 Uhr", selected_day="2027-05-24")
        self.assertEqual([(item["date"], item["title"]) for item in self.items()], [("2027-05-24", "Aqui há Peixe")])

    def test_a_day_named_in_the_message_wins_over_the_day_in_focus(self):
        reply = self.say("Welche Restaurants gibt es am 25.05.2027?", selected_day="2027-05-24")
        self.assertEqual(reply["suggestions"]["date"], "2027-05-25")

    def test_an_appointment_without_a_day_goes_to_the_day_in_focus(self):
        reply = self.say("Ich habe von 10 bis 12 Uhr ein Treffen im Kongresszentrum", selected_day="2027-05-25")
        self.assertIn("Eingetragen: Dienstag, 25.05., 10:00–12:00 Uhr · Treffen (Kongresszentrum)", reply["content"])
        # Right after that, another appointment without a day belongs to the same day.
        reply = self.say("Ich habe von 14 bis 15 Uhr eine Besprechung im Kongresszentrum")
        self.assertIn("Eingetragen: Dienstag, 25.05., 14:00–15:00 Uhr · Besprechung (Kongresszentrum)", reply["content"])
        # Without a day in the message, in the conversation or in the plan, the agent asks for the day.
        self.say("Danke!")
        reply = self.say("Ich habe von 16 bis 17 Uhr einen Vortrag im Kongresszentrum")
        self.assertIn("Diese Angabe konnte ich nicht übernehmen: Tag.", reply["content"])
        self.assertEqual(len(self.items()), 2)

    def test_a_day_in_focus_outside_the_stay_is_ignored(self):
        reply = self.say("Welche Restaurants gibt es?", selected_day="2027-06-30")
        self.assertEqual(reply["suggestions"]["date"], "2027-05-20")

    def test_the_day_in_focus_must_be_a_date(self):
        response = self.post("Welche Restaurants gibt es?", selected_day="morgen")
        self.assertEqual(response.status_code, 400)
        self.assertIn("selected_day", response.json()["error"]["fields"]["fields"])

    def test_the_day_in_focus_alone_changes_nothing(self):
        # The browser sends it with every message; it is never trip data.
        before = self.plan()
        self.say("Danke!", selected_day="2027-05-24")
        self.assertEqual(self.plan(), before)
        self.assertEqual(len(self.planner.requests), 1)

    # -- several things in one message ------------------------------------------

    def test_replacing_an_entry_is_a_removal_and_a_new_list(self):
        self.day()
        step = self.advance({"edit_action": "remove", "edit_target": "Aqui há Peixe", "suggest_kind": "restaurants",
                             "plan_date": "2027-05-22"})
        self.assertEqual(step.done, ["entry removed", "list of restaurants"])
        self.assertEqual(step.suggestions["kind"], "restaurants")

    def advance(self, answers):
        from planning.itinerary import load_itinerary
        from planning.trip_state import load_trip_state

        self.session.refresh_from_db()
        return day_plan.advance(
            load_itinerary(self.session), day_plan.extras(answers),
            state=load_trip_state(self.session), planner=self.planner,
        )


class EditStepTests(SimpleTestCase):
    """agent/day_plan.py on an itinerary in memory, with the answers an LLM would give."""

    def setUp(self):
        self.itinerary = Itinerary()
        self.itinerary.choose_main(example("response_round_trip.json")["journeys"][0])
        for date, start, end, kind, title in (
            ("2027-05-22", "10:00", "18:00", "appointment", "Konferenz"),
            ("2027-05-22", "19:00", "20:30", "restaurant", "Aqui há Peixe"),
            ("2027-05-23", "10:00", "11:30", "sight", "Castelo de São Jorge"),
            ("2027-05-23", None, None, "sight", "Museu do Fado"),
        ):
            self.itinerary.add_item({"date": date, "start": start, "end": end, "kind": kind, "title": title,
                                     "place": {"id": title, "name": title}})

    def step(self, focus_date=None, **answers):
        class State:
            @staticmethod
            def value(name):
                return {"destination": "Lissabon", "travelers": 2}[name]

        return day_plan.advance(self.itinerary, day_plan.extras(answers), state=State, planner=TripPlanner(),
                                focus_date=focus_date)

    def titles(self):
        return [item["title"] for item in self.itinerary.items]

    def test_a_message_about_something_else_is_none(self):
        self.assertIsNone(self.step())
        self.assertIsNone(self.step(plan_date="2027-05-22", plan_time="10:00"))

    def test_the_exact_title_from_the_list_of_entries(self):
        step = self.step(edit_action="remove", edit_target="Castelo de São Jorge")
        self.assertEqual((step.done, step.dates, step.problems), (["entry removed"], ["2027-05-23"], {}))
        self.assertNotIn("Castelo de São Jorge", self.titles())

    def test_part_of_a_title_and_a_longer_wording_both_fit(self):
        self.step(edit_action="remove", edit_target="fado")
        self.assertNotIn("Museu do Fado", self.titles())
        self.step(edit_action="remove", edit_target="die Konferenz am Samstag")
        self.assertNotIn("Konferenz", self.titles())

    def test_a_number_as_text_or_as_a_number(self):
        self.step(edit_action="remove", edit_target="2", plan_date="2027-05-22")
        self.assertEqual(self.titles(), ["Konferenz", "Castelo de São Jorge", "Museu do Fado"])
        self.step(edit_action="remove", edit_target=1, focus_date="2027-05-23")
        self.assertEqual(self.titles(), ["Konferenz", "Museu do Fado"])

    def test_a_number_without_a_day_is_asked_back(self):
        step = self.step(edit_action="remove", edit_target="2")
        self.assertIn("A number needs a day", step.problems["edit_target"])
        self.assertEqual(len(self.titles()), 4)

    def test_a_number_outside_the_day_is_explained(self):
        step = self.step(edit_action="remove", edit_target="5", plan_date="2027-05-22")
        self.assertIn("That day has 2 entries", step.problems["edit_target"])

    def test_the_only_entry_of_a_day_needs_no_name(self):
        self.step(edit_action="remove", edit_target="Aqui há Peixe")
        step = self.step(edit_action="move", plan_date="2027-05-22", plan_time="09:00")
        self.assertEqual(step.done, ["entry moved"])
        self.assertEqual(self.itinerary.day_items("2027-05-22")[0]["start"], "09:00")

    def test_without_a_name_several_entries_are_asked_about(self):
        step = self.step(edit_action="remove")
        self.assertIn("Several entries fit", step.problems["edit_target"])

    def test_a_kind_word_with_two_of_that_kind_is_asked_about(self):
        step = self.step(edit_action="remove", edit_target="die Sehenswürdigkeit")
        self.assertIn("Castelo de São Jorge (2027-05-23); Museu do Fado (2027-05-23)", step.problems["edit_target"])

    def test_an_appointment_keeps_its_end_when_only_the_start_is_new_and_it_had_none(self):
        self.itinerary.add_item({"date": "2027-05-24", "start": "09:00", "end": None, "kind": "appointment",
                                 "title": "Arzt", "place": {}})
        self.step(edit_action="move", edit_target="Arzt", plan_time="11:00")
        arzt = self.itinerary.day_items("2027-05-24")[0]
        self.assertEqual((arzt["start"], arzt["end"]), ("11:00", None))

    def test_a_new_end_changes_the_length(self):
        self.step(edit_action="move", edit_target="Konferenz", plan_end="16:00")
        konferenz = self.itinerary.day_items("2027-05-22")[0]
        self.assertEqual((konferenz["start"], konferenz["end"]), ("10:00", "16:00"))

    def test_moving_touches_both_days(self):
        step = self.step(edit_action="move", edit_target="Aqui há Peixe", move_to_date="2027-05-23")
        self.assertEqual(step.dates, ["2027-05-22", "2027-05-23"])
        self.assertEqual([item["title"] for item in self.itinerary.day_items("2027-05-23")],
                         ["Castelo de São Jorge", "Aqui há Peixe", "Museu do Fado"])

    def test_clearing_an_empty_day_is_a_problem_not_a_success(self):
        step = self.step(edit_action="clear_day", plan_date="2027-05-25")
        self.assertEqual(step.done, [])
        self.assertIn("Nothing is planned", step.problems["edit_target"])

    def test_showing_without_a_day_takes_the_day_in_focus_then_the_first_day(self):
        self.assertIn("Sonntag, 23.05.", self.step(edit_action="show_day", focus_date="2027-05-23").details[0])
        self.assertIn("Donnerstag, 20.05.", self.step(edit_action="show_day").details[0])

    def test_a_search_near_an_entry_of_the_plan_starts_at_that_entry(self):
        castle = {"id": "c", "name": "Castelo de São Jorge", "coordinates": {"latitude": 38.7139, "longitude": -9.1335}}
        self.itinerary.add_item({"date": "2027-05-24", "start": "10:00", "end": "11:30", "kind": "sight",
                                 "title": "Castelo de São Jorge", "place": castle})
        planner = TripPlanner()

        class State:
            @staticmethod
            def value(name):
                return {"destination": "Lissabon", "travelers": 2}[name]

        step = day_plan.advance(
            self.itinerary, {"suggest_kind": "restaurants", "suggest_near": "Castelo", "plan_date": "2027-05-24"},
            state=State, planner=planner,
        )
        center = planner.place_searches[-1]["center"]
        self.assertEqual((center["label"], center["latitude"]), ("Castelo de São Jorge", 38.7139))
        # No address search: the place is known.
        self.assertEqual(planner.geocodes, [])
        self.assertEqual(step.suggestions["near"]["label"], "Castelo de São Jorge")
        # A name that is no entry is looked up as before.
        day_plan.advance(
            self.itinerary, {"suggest_kind": "restaurants", "suggest_near": "Alfama", "plan_date": "2027-05-24"},
            state=State, planner=planner,
        )
        self.assertEqual(planner.geocodes, [("Alfama", "Lissabon")])

    def test_values_outside_the_schema_are_ignored(self):
        self.assertEqual(day_plan.extras({
            "edit_action": "explode", "edit_target": "  ", "move_to_date": "bald", "plan_date": None,
        }), {})
        self.assertEqual(day_plan.extras({"edit_action": "move", "edit_target": True}), {"edit_action": "move"})

    def test_the_entries_the_llm_is_shown(self):
        self.assertEqual(day_plan.entries(self.itinerary)[1], {
            "date": "2027-05-22", "start": "19:00", "title": "Aqui há Peixe", "kind": "restaurant",
        })


class EditReadingTests(SimpleTestCase):
    """llm/offline.py: the words for changes."""

    def read(self, text, asked=None):
        return day_plan.extras(extract(text, asked=asked))

    def test_remove(self):
        self.assertEqual(self.read("Streich das Restaurant"), {"edit_action": "remove", "edit_target": "Restaurant"})
        self.assertEqual(self.read("Lösche bitte das Castelo de São Jorge am 23.05.2027"), {
            "edit_action": "remove", "edit_target": "Castelo de São Jorge", "plan_date": "2027-05-23",
        })
        self.assertEqual(self.read("Streich Nummer 2"), {"edit_action": "remove", "edit_target": "2"})
        self.assertEqual(self.read("Nimm das Museum wieder raus"), {"edit_action": "remove", "edit_target": "Museum"})

    def test_move(self):
        self.assertEqual(self.read("Verschieb das Restaurant auf 20 Uhr"), {
            "edit_action": "move", "edit_target": "Restaurant", "plan_time": "20:00",
        })
        self.assertEqual(self.read("Verschiebe die Konferenz auf den 24.05.2027 um 9:30 Uhr"), {
            "edit_action": "move", "edit_target": "Konferenz", "move_to_date": "2027-05-24", "plan_time": "09:30",
        })

    def test_clear_and_show(self):
        self.assertEqual(self.read("Mach den 22.05.2027 wieder leer"), {"edit_action": "clear_day", "plan_date": "2027-05-22"})
        self.assertEqual(self.read("Zeig mir den 22.05.2027"), {"edit_action": "show_day", "plan_date": "2027-05-22"})
        self.assertEqual(self.read("Ich will den Tag noch mal überarbeiten"), {"edit_action": "show_day"})
        self.assertEqual(self.read("Was habe ich am 23.05.2027 vor?"), {"edit_action": "show_day", "plan_date": "2027-05-23"})

    def test_a_change_searches_nothing_and_picks_nothing(self):
        # "Restaurant" and "Museum" would otherwise start a search for places.
        for text in ("Streich das Restaurant", "Verschieb das Museum auf 15 Uhr"):
            with self.subTest(text=text):
                found = self.read(text, asked="picked_place")
                self.assertNotIn("suggest_kind", found)
                self.assertNotIn("picked_place", found)

    def test_a_change_is_no_address_and_no_trip_data(self):
        for asked in ("accommodation_address", "home_address"):
            data = extract("Streich das Restaurant am 23.05.2027", asked=asked)
            self.assertIsNone(data[asked])
            self.assertEqual((data["departure_earliest"], data["return_earliest"]), (None, None))

    def test_picking_stays_picking(self):
        self.assertEqual(self.read("Nimm die zweite", asked="picked_place"), {"picked_place": 2})
        self.assertEqual(self.read("Nummer 2 um 19 Uhr", asked="picked_place"), {"picked_place": 2, "plan_time": "19:00"})
