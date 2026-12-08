"""Evaluation of the agentic mode (agentic/evaluation.py).

    python manage.py agent_eval                    scripted model, fixed data, no network
    python manage.py agent_eval --model live       the configured model (Gemini)
    python manage.py agent_eval --suite flights    only: flight specialist against a direct search_flights call
    python manage.py agent_eval --suite routing    only: does the orchestrator pick the right tools per request
    python manage.py agent_eval --json out.json    the results as JSON as well

The flight suite runs live against the MCP server; the routing suite always
against the fixed data of FakeMcp, so only the model's choice varies.
"""

import json

from django.core.management.base import BaseCommand, CommandError

from agent.toolbox import McpToolBox
from agentic.chat_model import model_factory
from agentic.evaluation import evaluate, evaluate_routing
from agentic.orchestrator import AgentUnavailable


class Command(BaseCommand):
    help = "Evaluates the agentic mode: the flight specialist against a direct call, and the orchestrator's routing."

    def add_arguments(self, parser):
        parser.add_argument("--model", choices=["scripted", "live"], default="scripted")
        parser.add_argument("--suite", choices=["flights", "routing", "all"], default="all")
        parser.add_argument("--json", dest="json_path", help="Also write the results to this file.")

    def handle(self, *args, model, suite, json_path, **options):
        live = model == "live"
        make_model = None
        if live:
            try:
                make_model = model_factory()
            except AgentUnavailable as error:
                raise CommandError(str(error)) from None
        results = {}
        if suite in ("flights", "all"):
            results["flights"] = evaluate(live=live, make_model=make_model, box_factory=McpToolBox)
            self._flights(results["flights"])
        if suite in ("routing", "all"):
            if results:
                self.stdout.write("")
            results["routing"] = evaluate_routing(live=live, make_model=make_model)
            self._routing(results["routing"])
        if json_path:
            with open(json_path, "w", encoding="utf-8") as handle:
                json.dump(results, handle, ensure_ascii=False, indent=1)

    def _flights(self, result: dict) -> None:
        write = self.stdout.write
        write(f"Flights – mode: {result['mode']}" + (
            " (picks of the specialist are scripted: checks the harness only)" if result["mode"] == "scripted" else ""))
        write(f"{'case':20} {'wish':28} {'method':10} {'pick':22} {'fits':5} {'best':5} {'model':>5} {'tools':>5} "
              f"{'ms':>7}")
        for row in result["rows"]:
            for method in ("direct", "specialist"):
                item = row[method]
                write(f"{row['case']:20} {row['wish']:28} {method:10} {str(item['pick']):22} "
                      f"{'yes' if item['fits'] else 'no':5} {'yes' if item['best'] else 'no':5} "
                      f"{item['model_calls']:>5} {item['tool_calls']:>5} {item['ms']:>7}")
        write("")
        for method, total in result["totals"].items():
            write(f"{method:10} fits {total['fits']}/{total['cases']}, best {total['best']}/{total['cases']}, "
                  f"model calls {total['model_calls']}, tool calls {total['tool_calls']}, "
                  f"median {total['ms_median']} ms")

    def _routing(self, result: dict) -> None:
        write = self.stdout.write
        write(f"Routing – mode: {result['mode']}" + (
            " (the tool choice is scripted: checks the harness only)" if result["mode"] == "scripted" else ""))
        write(f"{'case':16} {'pass':5} {'kind':10} {'model':>5} {'tools':>5} {'ms':>7}  used / missing / forbidden used")
        for row in result["rows"]:
            detail = ", ".join(row["used"]) or "–"
            if row["missing"]:
                detail += f" / missing: {', '.join(row['missing'])}"
            if row["forbidden_used"]:
                detail += f" / forbidden: {', '.join(row['forbidden_used'])}"
            if row["by_code"]:
                detail += f" / by code: {', '.join(row['by_code'])}"
            if row.get("error"):
                detail += f" / error: {row['error']}"
            write(f"{row['case']:16} {'yes' if row['passed'] else 'no':5} {str(row['kind']):10} "
                  f"{row['model_calls']:>5} {row['tool_calls']:>5} {row['ms']:>7}  {detail}")
        total = result["totals"]
        write("")
        write(f"routing    passed {total['passed']}/{total['cases']}, model calls {total['model_calls']}, "
              f"tool calls {total['tool_calls']}, median {total['ms_median']} ms")
