"""The evaluation harness (manage.py agent_eval) with the scripted model: reproducible, no network."""

import io

from django.core.management import call_command
from django.test import SimpleTestCase

from agentic.evaluation import CASES, evaluate
from agentic.limits import Limits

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
        self.assertIn("Mode: scripted", text)
        self.assertIn("specialist fits 5/5, best 5/5", text)
        self.assertIn("direct     fits 1/5, best 1/5", text)
