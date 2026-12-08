"""Flight specialist against a direct search_flights call on the same data (agentic/evaluation.py).

    python manage.py agent_eval                  scripted model, fixed options, no network
    python manage.py agent_eval --model live     the configured model (Gemini) and the MCP server
    python manage.py agent_eval --json out.json  the results as JSON as well
"""

import json

from django.core.management.base import BaseCommand, CommandError

from agent.toolbox import McpToolBox
from agentic.chat_model import model_factory
from agentic.evaluation import evaluate
from agentic.orchestrator import AgentUnavailable


class Command(BaseCommand):
    help = "Compares the flight specialist agent with a direct search_flights call on the same data."

    def add_arguments(self, parser):
        parser.add_argument("--model", choices=["scripted", "live"], default="scripted")
        parser.add_argument("--json", dest="json_path", help="Also write the results to this file.")

    def handle(self, *args, model, json_path, **options):
        live = model == "live"
        make_model = None
        if live:
            try:
                make_model = model_factory()
            except AgentUnavailable as error:
                raise CommandError(str(error)) from None
        result = evaluate(live=live, make_model=make_model, box_factory=McpToolBox)
        self._table(result)
        if json_path:
            with open(json_path, "w", encoding="utf-8") as handle:
                json.dump(result, handle, ensure_ascii=False, indent=1)

    def _table(self, result: dict) -> None:
        write = self.stdout.write
        write(f"Mode: {result['mode']}" + (" (picks of the specialist are scripted: checks the harness only)"
                                            if result["mode"] == "scripted" else ""))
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
