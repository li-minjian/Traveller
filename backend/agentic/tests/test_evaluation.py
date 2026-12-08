"""The evaluation harness (manage.py agent_eval) with the scripted model: reproducible, no network."""

import dataclasses
import io

from django.core.management import call_command
from django.test import SimpleTestCase

from agentic.evaluation import CASES, ROUTES, evaluate, evaluate_routing
from agentic.limits import Limits
from agentic.testing import call

LIMITS = Limits(deadline_seconds=60, specialist_model_calls=4, specialist_tool_calls=3)


class EvaluationTests(SimpleTestCase):
    def test_both_ways_answer_every_case_on_the_same_options(self):
        result = evaluate(live=False, limits=LIMITS)
        self.assertEqual([row["case"] for row in result["rows"]], [case.name for case in CASES])
        # The direct call takes the cheapest option: right only when there is no wish.
        direct = {row["case"]: row["direct"] for row in result["rows"]}
        self.assertEqual([name for name, item in direct.items() if item["fits"]], ["ohne_wunsch"])
        self.assertEqual(result["totals"]["direct"]["model_calls"], 0)
        # The scripted specialist picks the best fitting option: the scoring must say so.
        self.assertEqual(result["totals"]["specialist"]["best"], len(CASES))
        self.assertEqual(result["totals"]["specialist"]["model_calls"], 2 * len(CASES))
        self.assertEqual(result["totals"]["specialist"]["tool_calls"], len(CASES))

    def test_the_scoring_takes_the_cheapest_of_the_fitting_options(self):
        rows = {row["case"]: row for row in evaluate(live=False, limits=LIMITS)["rows"]}
        # Return not before 10:00: three pairs fit, the cheapest of them is outbound bl1 with return lb2.
        self.assertEqual(rows["rückflug_spät"]["specialist"]["pick"], "bl1+lb2")
        self.assertEqual(rows["direkt"]["specialist"]["pick"], "bl5")

    def test_the_command_prints_a_table_and_the_totals(self):
        out = io.StringIO()
        call_command("agent_eval", stdout=out)
        text = out.getvalue()
        self.assertIn("Flights – mode: scripted", text)
        self.assertIn("specialist fits 5/5, best 5/5", text)
        self.assertIn("direct     fits 1/5, best 1/5", text)
        self.assertIn("Routing – mode: scripted", text)
        self.assertIn("routing    passed 5/5", text)


class RoutingTests(SimpleTestCase):
    def test_the_ideal_tool_choice_passes_every_case(self):
        result = evaluate_routing(live=False, limits=LIMITS)
        self.assertEqual([row["case"] for row in result["rows"]], [case.name for case in ROUTES])
        self.assertEqual([row for row in result["rows"] if not row["passed"]], [])
        rows = {row["case"]: row for row in result["rows"]}
        self.assertEqual(rows["lokaler_weg"]["used"], ["find_location", "taxi_estimate", "transit_connections"])
        self.assertEqual((rows["fehlende_daten"]["kind"], rows["fehlende_daten"]["used"]), ("questions", []))

    def test_a_wrong_tool_or_a_missing_one_fails_the_case(self):
        local = next(case for case in ROUTES if case.name == "lokaler_weg")
        # The model plans a local way with a flight search and leaves out the timetable.
        wrong = dataclasses.replace(local, script=(
            local.script[0], local.script[1], local.script[2],
            call("flight_specialist", task="Flug"),
            call("search_flights", origin="Lissabon", destination="Lissabon", departure_earliest="2027-06-12"),
            call("FlightPick", status="no_results", reason="Nichts."),
            local.script[4], local.script[5],
        ))
        row = evaluate_routing(live=False, limits=LIMITS, cases=(wrong,))["rows"][0]
        self.assertFalse(row["passed"])
        self.assertEqual(row["missing"], ["transit_connections"])
        self.assertEqual(row["forbidden_used"], ["flight_specialist", "search_flights"])

    def test_a_step_the_code_did_itself_is_not_the_models(self):
        trip = next(case for case in ROUTES if case.name == "reise_mit_hotel")
        # The orchestrator ends without plan_door_to_door; the code plans the trip from door to door.
        lazy = dataclasses.replace(trip, script=(
            *trip.script[:8], call("PlanChoice", summary="Flug und Hotel.", flight_id="F1", stay_id="P1"),
        ))
        row = evaluate_routing(live=False, limits=LIMITS, cases=(lazy,))["rows"][0]
        self.assertEqual(row["by_code"], ["plan_door_to_door"])
        self.assertEqual(row["missing"], ["plan_door_to_door"])
        self.assertFalse(row["passed"])
