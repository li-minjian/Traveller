"""The API of the agentic mode: turns in the background, lease, limits, isolation from the guided chat."""

import datetime
import threading
import time
from unittest import mock

from django.test import TestCase, TransactionTestCase, modify_settings, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from agentic import lease, turns
from agentic.models import AgentConversation, AgentMessage, AgentTurn
from agentic.testing import FakeMcp, call, scripted, with_usage
from planning.models import PlanningSession

LIVE = {"LLM_PROVIDER": "gemini", "LLM_API_KEY": "test-key", "MCP_SERVER_URL": "http://mcp.test/mcp"}
LOCAL_WAY = dict(task="local_way", local_from="Rua Augusta 10, Lissabon", local_to="Flughafen Lissabon",
                 local_time="2027-06-12T12:00", local_time_is_arrival=True)


def local_way_script():
    return scripted(
        with_usage(call("BriefUpdate", **LOCAL_WAY), 900, 60),
        call("find_location", query="Rua Augusta 10, Lissabon"),
        call("find_location", query="Flughafen Lissabon"),
        call("taxi_estimate", origin_id="L1", destination_id="L2", arrive_by="2027-06-12T12:00:00+01:00"),
        with_usage(call("PlanChoice", summary="Ein Taxi zum Flughafen.", way_ids=["X1"]), 2400, 80),
    )


class Turns:
    def setUp(self):
        self.client = APIClient()
        self.box = self.make_box()
        patcher = mock.patch("agentic.turns.McpToolBox", lambda **kwargs: self.box)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_box(self):
        return FakeMcp()

    def conversation(self):
        return self.client.post("/api/v1/agent-conversations/", format="json").json()

    def send(self, conversation_id, text, script):
        with mock.patch("agentic.views.model_factory", return_value=script):
            return self.client.post(f"/api/v1/agent-conversations/{conversation_id}/messages/", {"text": text},
                                    format="json")

    def turn(self, conversation_id, turn_id):
        return self.client.get(f"/api/v1/agent-conversations/{conversation_id}/turns/{turn_id}/")

    def result(self, response):
        """The result of a turn that ran inline: the POST answers with the finished turn."""
        self.assertEqual(response.status_code, 202, response.content)
        body = response.json()
        self.assertEqual(body["status"], "done", body)
        return body["result"]


@override_settings(**LIVE, AGENTIC_RUN_INLINE=True)
class TurnTests(Turns, TestCase):
    def test_a_turn_stores_the_question_and_the_reply_and_the_brief(self):
        conversation = self.conversation()
        result = self.result(self.send(conversation["id"], "Wie komme ich zum Flughafen?", local_way_script()))
        self.assertEqual(result["reply"]["kind"], "proposal")
        self.assertEqual(result["reply"]["proposal"]["ways"][0]["mode"], "taxi")
        self.assertEqual(result["reply"]["run"]["tool_calls"], 3)
        self.assertEqual(result["brief"]["task"], "local_way")
        stored = self.client.get(f"/api/v1/agent-conversations/{conversation['id']}/").json()
        self.assertEqual([message["role"] for message in stored["messages"]], ["user", "assistant"])
        self.assertEqual(stored["brief"]["local_to"], "Flughafen Lissabon")
        self.assertIsNone(stored["running_turn"])

    def test_the_turn_can_be_asked_for_and_names_its_steps(self):
        conversation = self.conversation()
        sent = self.send(conversation["id"], "Wie komme ich zum Flughafen?", local_way_script()).json()
        asked = self.turn(conversation["id"], sent["id"]).json()
        self.assertEqual((asked["status"], asked["text"]), ("done", "Wie komme ich zum Flughafen?"))
        self.assertEqual(asked["result"]["reply"]["id"], sent["result"]["reply"]["id"])
        self.assertEqual([step["text"] for step in asked["steps"]], [
            "Nachricht lesen", "Orchestrator plant die Anfrage", "Ort suchen: Rua Augusta 10, Lissabon",
            "Ort suchen: Flughafen Lissabon", "Taxifahrt schätzen",
            "Vorschlag aus den geprüften Ergebnissen zusammenstellen",
        ])
        times = [step["ms"] for step in asked["steps"]]
        self.assertEqual(times, sorted(times))
        other = self.conversation()
        self.assertEqual(self.turn(other["id"], sent["id"]).status_code, 404)

    def test_the_tokens_of_all_model_calls_are_counted(self):
        conversation = self.conversation()
        result = self.result(self.send(conversation["id"], "Wie komme ich zum Flughafen?", local_way_script()))
        run = result["reply"]["run"]
        self.assertEqual((run["input_tokens"], run["output_tokens"]), (3300, 140))
        self.assertEqual(result["reply"]["proposal"]["run"]["input_tokens"], 3300)

    def test_questions_and_continuing_in_the_same_conversation(self):
        conversation = self.conversation()
        first = self.result(self.send(conversation["id"], "Ich will nach Lissabon",
                                      scripted(call("BriefUpdate", task="trip", destination="Lissabon"))))
        self.assertEqual(first["reply"]["kind"], "questions")
        self.assertEqual(len(first["reply"]["questions"]), 4)
        second = self.result(self.send(conversation["id"], "Ab Berlin, nur hin, am 20.05.2027, allein", scripted(
            call("BriefUpdate", origin="Berlin", departure_date="2027-05-20", one_way=True, travelers=1),
            call("flight_specialist", task="Hinflug"),
            call("search_flights", origin="Berlin", destination="Lissabon", departure_earliest="2027-05-20"),
            call("FlightPick", status="found", flight_id="F1", reason="früh"),
            call("plan_door_to_door", flight_id="F1"),
            call("PlanChoice", summary="Ein früher Flug.", flight_id="F1", trip_id="R1"),
        )))
        self.assertEqual(second["reply"]["kind"], "proposal")
        self.assertEqual(second["brief"]["destination"], "Lissabon")
        self.assertEqual(AgentMessage.objects.filter(conversation_id=conversation["id"]).count(), 4)

    def test_a_running_turn_blocks_a_second_one(self):
        conversation = self.conversation()
        token = lease.acquire(conversation["id"], 60)
        response = self.send(conversation["id"], "Hallo", local_way_script())
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "conversation_busy"))
        self.assertFalse(AgentTurn.objects.exists())
        lease.release(conversation["id"], token)
        self.result(self.send(conversation["id"], "Hallo", local_way_script()))

    def test_a_failed_turn_stores_nothing_and_frees_the_conversation(self):
        conversation = self.conversation()
        with self.assertLogs("agentic.orchestrator", "WARNING"):
            response = self.send(conversation["id"], "Hallo", scripted())
        body = response.json()
        self.assertEqual((response.status_code, body["status"], body["error"]["code"]),
                         (202, "failed", "agent_unavailable"))
        self.assertIsNone(body["result"])
        self.assertFalse(AgentMessage.objects.exists())
        self.assertIsNone(AgentConversation.objects.get(pk=conversation["id"]).lease_token)
        self.assertEqual(turns.slots.running, 0)

    def test_an_error_in_the_code_fails_the_turn_and_frees_the_conversation(self):
        conversation = self.conversation()
        with mock.patch("agentic.turns.run_turn", side_effect=KeyError("boom")), \
                self.assertLogs("agentic.turns", "ERROR"):
            body = self.send(conversation["id"], "Hallo", local_way_script()).json()
        self.assertEqual((body["status"], body["error"]["code"]), ("failed", "internal_error"))
        self.assertNotIn("boom", body["error"]["message"])
        self.assertIsNone(AgentConversation.objects.get(pk=conversation["id"]).lease_token)
        self.assertEqual(turns.slots.running, 0)

    @override_settings(AGENTIC_MAX_PARALLEL_TURNS=0)
    def test_when_all_slots_are_taken_the_turn_is_refused(self):
        conversation = self.conversation()
        response = self.send(conversation["id"], "Hallo", local_way_script())
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (503, "agent_busy"))
        self.assertFalse(AgentTurn.objects.exists())
        self.assertIsNone(AgentConversation.objects.get(pk=conversation["id"]).lease_token)

    def test_a_turn_whose_thread_went_away_is_marked_lost_and_frees_the_conversation(self):
        conversation = self.conversation()
        token = lease.acquire(conversation["id"], 600)
        turn = AgentTurn.objects.create(conversation_id=conversation["id"], text="Hallo", lease_token=token,
                                        alive_at=timezone.now() - datetime.timedelta(minutes=1))
        with self.assertLogs("agentic.turns", "WARNING"):
            stored = self.client.get(f"/api/v1/agent-conversations/{conversation['id']}/").json()
        self.assertIsNone(stored["running_turn"])
        asked = self.turn(conversation["id"], turn.pk).json()
        self.assertEqual((asked["status"], asked["error"]["code"]), ("failed", "turn_lost"))
        self.assertIsNone(AgentConversation.objects.get(pk=conversation["id"]).lease_token)
        self.result(self.send(conversation["id"], "Hallo", local_way_script()))

    def test_a_running_turn_is_shown_with_the_conversation(self):
        conversation = self.conversation()
        token = lease.acquire(conversation["id"], 600)
        turn = AgentTurn.objects.create(conversation_id=conversation["id"], text="Hallo", lease_token=token,
                                        alive_at=timezone.now(), steps=[{"ms": 5, "text": "Nachricht lesen"}])
        stored = self.client.get(f"/api/v1/agent-conversations/{conversation['id']}/").json()
        self.assertEqual(stored["running_turn"]["id"], str(turn.pk))
        self.assertEqual(stored["running_turn"]["steps"][0]["text"], "Nachricht lesen")

    def test_input_is_checked(self):
        conversation = self.conversation()
        response = self.client.post(f"/api/v1/agent-conversations/{conversation['id']}/messages/", {"text": ""},
                                    format="json")
        self.assertEqual(response.status_code, 400)
        missing = "/api/v1/agent-conversations/00000000-0000-0000-0000-000000000000/messages/"
        self.assertEqual(self.client.post(missing, {"text": "x"}, format="json").status_code, 404)
        unknown_turn = self.turn(conversation["id"], "00000000-0000-0000-0000-000000000000")
        self.assertEqual(unknown_turn.status_code, 404)


@override_settings(LLM_PROVIDER="offline", LLM_API_KEY="")
class WithoutModelTests(TestCase):
    """Without a model (LLM_PROVIDER=offline, as in CI and on Shared DEV) only this mode is unavailable."""

    def test_the_agentic_mode_says_so_and_the_guided_chat_is_untouched(self):
        client = APIClient()
        session = client.post("/api/v1/planning-sessions/", {"title": "Geführt"}, format="json").json()
        conversation = client.post("/api/v1/agent-conversations/", format="json").json()
        response = client.post(f"/api/v1/agent-conversations/{conversation['id']}/messages/", {"text": "Lissabon"},
                               format="json")
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (503, "agent_unavailable"))
        self.assertIn("geführte Modus", response.json()["error"]["message"])
        self.assertFalse(AgentTurn.objects.exists())
        guided = client.post(f"/api/v1/planning-sessions/{session['id']}/messages/",
                             {"text": "Ich will von Berlin nach Lissabon"}, format="json")
        self.assertEqual(guided.status_code, 201)
        self.assertEqual(PlanningSession.objects.get(pk=session["id"]).messages.count(), 2)


class GatedMcp(FakeMcp):
    """Holds every tool call until the test opens the gate."""

    def __init__(self):
        super().__init__()
        self.gate = threading.Event()

    def call(self, name, args):
        self.gate.wait(timeout=10)
        return super().call(name, args)


@override_settings(**LIVE, AGENTIC_RUN_INLINE=False, AGENTIC_MAX_PARALLEL_TURNS=1)
@mock.patch("agentic.turns.FLUSH_SECONDS", 0.05)
class BackgroundTests(Turns, TransactionTestCase):
    """The turn runs in its own thread; no transaction and no row lock is open while the tools run.

    TransactionTestCase: no test transaction, so the thread sees what the request wrote, and
    `in_transaction` is what the tools really see.
    """

    def make_box(self):
        return GatedMcp()

    def wait_for(self, conversation_id, turn_id, until, seconds=10):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            body = self.turn(conversation_id, turn_id).json()
            if until(body):
                return body
            time.sleep(0.02)
        self.fail(f"turn did not get there: {body}")

    def test_the_request_returns_at_once_and_the_turn_finishes_in_the_background(self):
        conversation = self.conversation()
        response = self.send(conversation["id"], "Wie komme ich zum Flughafen?", local_way_script())
        self.assertEqual(response.status_code, 202, response.content)
        started = response.json()
        self.assertEqual((started["status"], started["result"]), ("running", None))

        # While it waits for the first tool: its progress, the conversation shows it, a second turn waits.
        running = self.wait_for(conversation["id"], started["id"],
                                lambda body: any(step["text"].startswith("Ort suchen") for step in body["steps"]))
        self.assertEqual(running["status"], "running")
        stored = self.client.get(f"/api/v1/agent-conversations/{conversation['id']}/").json()
        self.assertEqual(stored["running_turn"]["id"], started["id"])
        self.assertEqual(stored["messages"], [])
        again = self.send(conversation["id"], "Noch was", local_way_script())
        self.assertEqual((again.status_code, again.json()["error"]["code"]), (409, "conversation_busy"))
        other = self.conversation()
        busy = self.send(other["id"], "Hallo", local_way_script())
        self.assertEqual((busy.status_code, busy.json()["error"]["code"]), (503, "agent_busy"))

        self.box.gate.set()
        done = self.wait_for(conversation["id"], started["id"], lambda body: body["status"] != "running")
        self.assertEqual(done["status"], "done", done)
        self.assertEqual(done["result"]["reply"]["proposal"]["ways"][0]["mode"], "taxi")
        self.assertEqual(len(self.box.calls), 3)
        self.assertEqual({item["in_transaction"] for item in self.box.calls}, {False})
        self.assertEqual(AgentMessage.objects.filter(conversation_id=conversation["id"]).count(), 2)
        self.assertIsNone(AgentConversation.objects.get(pk=conversation["id"]).lease_token)
        deadline = time.monotonic() + 5
        while turns.slots.running and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(turns.slots.running, 0)


@modify_settings(MIDDLEWARE={"append": "django.contrib.sessions.middleware.SessionMiddleware"})
@override_settings(**LIVE, ISOLATE_PLANNING_SESSIONS=True,
                   SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
                   SESSION_COOKIE_NAME="__Host-traveller", SESSION_COOKIE_SECURE=True)
class IsolationTests(Turns, TestCase):
    def test_another_browser_does_not_see_the_conversation_or_its_turns(self):
        conversation = self.conversation()
        turn = AgentTurn.objects.create(conversation_id=conversation["id"], text="Hallo",
                                        status=AgentTurn.Status.DONE)
        other = APIClient()
        self.assertEqual(other.get(f"/api/v1/agent-conversations/{conversation['id']}/").status_code, 404)
        self.assertEqual(other.get(f"/api/v1/agent-conversations/{conversation['id']}/turns/{turn.pk}/").status_code,
                         404)
        self.assertEqual(self.client.get(f"/api/v1/agent-conversations/{conversation['id']}/").status_code, 200)
        self.assertEqual(self.turn(conversation["id"], turn.pk).status_code, 200)
