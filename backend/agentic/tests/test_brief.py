import datetime

from django.test import SimpleTestCase

from agentic.brief import BriefUpdate, budget, check, merge, missing_fields, questions_text

TODAY = datetime.date(2026, 12, 8)


class BriefTests(SimpleTestCase):
    def test_a_message_only_adds_what_it_says(self):
        brief = merge({}, BriefUpdate(destination="Lissabon", travelers=2))
        self.assertEqual((brief["task"], brief["destination"], brief["travelers"]), ("trip", "Lissabon", 2))
        brief = merge(brief, BriefUpdate(origin="Berlin"))
        self.assertEqual((brief["destination"], brief["origin"], brief["travelers"]), ("Lissabon", "Berlin", 2))

    def test_return_and_one_way_replace_each_other(self):
        brief = merge({}, BriefUpdate(task="trip", one_way=True))
        brief = merge(brief, BriefUpdate(return_date="2027-05-24"))
        self.assertFalse(brief["one_way"])
        brief = merge(brief, BriefUpdate(one_way=True))
        self.assertIsNone(brief["return_date"])

    def test_required_data_per_kind_of_request(self):
        self.assertEqual(missing_fields({}), ["task"])
        self.assertEqual(missing_fields({"task": "trip", "origin": "Berlin"}),
                         ["destination", "departure_date", "return", "travelers"])
        self.assertEqual(missing_fields({"task": "trip", "origin": "A", "destination": "B", "departure_date": "x",
                                         "one_way": True, "travelers": 1}), [])
        self.assertEqual(missing_fields({"task": "local_way", "local_from": "Hotel"}), ["local_to", "local_time"])
        self.assertEqual(missing_fields({"task": "places", "places_kind": "sights"}), ["places_near"])

    def test_bad_values_are_dropped_and_said(self):
        brief, missing, notes = check({"task": "trip", "origin": "Berlin", "destination": "Lissabon",
                                       "departure_date": "2027-05-24", "return_date": "2027-05-20",
                                       "travelers": 12}, TODAY)
        self.assertIsNone(brief["return_date"])
        self.assertIsNone(brief["travelers"])
        self.assertEqual([item["field"] for item in missing], ["return", "travelers"])
        self.assertEqual(len(notes), 2)

    def test_questions_go_out_together(self):
        _, missing, notes = check({"task": "trip", "destination": "Lissabon"}, TODAY)
        text = questions_text(missing, notes)
        self.assertIn("Von welcher Stadt", text)
        self.assertIn("Wie viele Personen", text)
        self.assertIn("in einer Nachricht", text)

    def test_budget_for_the_route_calculator(self):
        self.assertIsNone(budget({}))
        self.assertEqual(budget({"budget_eur": 800, "budget_per_person": True}),
                         {"amount": 800.0, "currency": "EUR", "basis": "per_person"})
