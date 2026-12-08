"""The API of the agentic mode: turns, lease, isolation from the guided chat."""

from unittest import mock

from django.test import TestCase, TransactionTestCase, modify_settings, override_settings
from rest_framework.test import APIClient

from agentic import lease
from agentic.models import AgentConversation, AgentMessage
from agentic.testing import FakeMcp, call, scripted
from planning.models import PlanningSession

LIVE = {"LLM_PROVIDER": "gemini", "LLM_API_KEY": "test-key", "MCP_SERVER_URL": "http://mcp.test/mcp"}
LOCAL_WAY = dict(task="local_way", local_from="Rua Augusta 10, Lissabon", local_to="Flughafen Lissabon",
                 local_time="2027-06-12T12:00", local_time_is_arrival=True)


def local_way_script():
    return scripted(
        call("BriefUpdate", **LOCAL_WAY),
        call("find_location", query="Rua Augusta 10, Lissabon"),
        call("find_location", query="Flughafen Lissabon"),
        call("taxi_estimate", origin_id="L1", destination_id="L2", arrive_by="2027-06-12T12:00:00+01:00"),
        call("PlanChoice", summary="Ein Taxi zum Flughafen.", way_ids=["X1"]),
    )


class Turns:
    def setUp(self):
        self.client = APIClient()
        self.box = FakeMcp()
        for target, value in (("agentic.views.McpToolBox", lambda **kwargs: self.box),):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def conversation(self):
        return self.client.post("/api/v1/agent-conversations/", format="json").json()

    def send(self, conversation_id, text, script):
        with mock.patch("agentic.views.model_factory", return_value=script):
            return self.client.post(f"/api/v1/agent-conversations/{conversation_id}/messages/", {"text": text},
                                    format="json")


@override_settings(**LIVE)
class TurnTests(Turns, TestCase):
    def test_a_turn_stores_the_question_and_the_reply_and_the_brief(self):
        conversation = self.conversation()
        response = self.send(conversation["id"], "Wie komme ich zum Flughafen?", local_way_script())
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["reply"]["kind"], "proposal")
        self.assertEqual(body["reply"]["proposal"]["ways"][0]["mode"], "taxi")
        self.assertEqual(body["reply"]["run"]["tool_calls"], 3)
        self.assertEqual(body["brief"]["task"], "local_way")
        stored = self.client.get(f"/api/v1/agent-conversations/{conversation['id']}/").json()
        self.assertEqual([message["role"] for message in stored["messages"]], ["user", "assistant"])
        self.assertEqual(stored["brief"]["local_to"], "Flughafen Lissabon")

    def test_questions_and_continuing_in_the_same_conversation(self):
        conversation = self.conversation()
        first = self.send(conversation["id"], "Ich will nach Lissabon",
                          scripted(call("BriefUpdate", task="trip", destination="Lissabon"))).json()
        self.assertEqual(first["reply"]["kind"], "questions")
        self.assertEqual(len(first["reply"]["questions"]), 4)
        second = self.send(conversation["id"], "Ab Berlin, nur hin, am 20.05.2027, allein", scripted(
            call("BriefUpdate", origin="Berlin", departure_date="2027-05-20", one_way=True, travelers=1),
            call("flight_specialist", task="Hinflug"),
            call("search_flights", origin="Berlin", destination="Lissabon", departure_earliest="2027-05-20"),
            call("FlightPick", status="found", flight_id="F1", reason="früh"),
            call("plan_door_to_door", flight_id="F1"),
            call("PlanChoice", summary="Ein früher Flug.", flight_id="F1", trip_id="R1"),
        )).json()
        self.assertEqual(second["reply"]["kind"], "proposal")
        self.assertEqual(second["brief"]["destination"], "Lissabon")
        self.assertEqual(AgentMessage.objects.filter(conversation_id=conversation["id"]).count(), 4)

    def test_a_running_turn_blocks_a_second_one(self):
        conversation = self.conversation()
        token = lease.acquire(conversation["id"], 60)
        response = self.send(conversation["id"], "Hallo", local_way_script())
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "conversation_busy"))
        lease.release(conversation["id"], token)
        self.assertEqual(self.send(conversation["id"], "Hallo", local_way_script()).status_code, 201)

    def test_a_failed_turn_stores_nothing_and_frees_the_conversation(self):
        conversation = self.conversation()
        with self.assertLogs("agentic.orchestrator", "WARNING"):
            response = self.send(conversation["id"], "Hallo", scripted())
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (503, "agent_unavailable"))
        self.assertFalse(AgentMessage.objects.exists())
        self.assertIsNone(AgentConversation.objects.get(pk=conversation["id"]).lease_token)

    def test_input_is_checked(self):
        conversation = self.conversation()
        response = self.client.post(f"/api/v1/agent-conversations/{conversation['id']}/messages/", {"text": ""},
                                    format="json")
        self.assertEqual(response.status_code, 400)
        missing = "/api/v1/agent-conversations/00000000-0000-0000-0000-000000000000/messages/"
        self.assertEqual(self.client.post(missing, {"text": "x"}, format="json").status_code, 404)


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
        guided = client.post(f"/api/v1/planning-sessions/{session['id']}/messages/",
                             {"text": "Ich will von Berlin nach Lissabon"}, format="json")
        self.assertEqual(guided.status_code, 201)
        self.assertEqual(PlanningSession.objects.get(pk=session["id"]).messages.count(), 2)


@override_settings(**LIVE)
class NoTransactionTests(Turns, TransactionTestCase):
    """No transaction and no row lock is open while the tools run (TransactionTestCase: no test transaction)."""

    def test_tools_run_outside_any_transaction(self):
        conversation = self.conversation()
        self.assertEqual(self.send(conversation["id"], "Weg", local_way_script()).status_code, 201)
        self.assertEqual(len(self.box.calls), 3)
        self.assertEqual({item["in_transaction"] for item in self.box.calls}, {False})


@modify_settings(MIDDLEWARE={"append": "django.contrib.sessions.middleware.SessionMiddleware"})
@override_settings(**LIVE, ISOLATE_PLANNING_SESSIONS=True,
                   SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
                   SESSION_COOKIE_NAME="__Host-traveller", SESSION_COOKIE_SECURE=True)
class IsolationTests(Turns, TestCase):
    def test_another_browser_does_not_see_the_conversation(self):
        conversation = self.conversation()
        other = APIClient()
        self.assertEqual(other.get(f"/api/v1/agent-conversations/{conversation['id']}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/agent-conversations/{conversation['id']}/").status_code, 200)
