"""AG13: the chat keeps working when the LLM stumbles.

* A rate limit is retried once (llm/tests.py). If the LLM still fails while it
  only words the reply, the user gets the text the code wrote instead of an
  error; what was understood is stored.
* If the LLM fails while reading the message, nothing is stored and the
  client can send the message again.
* Two messages of one session at the same time do not overwrite each other.
* The offline stand-in never moves a year the user wrote.
"""

import datetime
import threading
from unittest.mock import patch

from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from agent import texts
from agent.main_agent import handle_message
from agent.tests import TODAY, StubPlanner, complete_state, example, extraction
from llm import FakeLLM, LLMQuotaExceeded, LLMTimeout, LLMUnavailable
from llm.offline import extract
from planning.models import Message, PlanningSession
from planning.trip_state import TripState


def turn(state, text, llm, planner=None, **options):
    with patch("llm.base.logger"), patch("agent.main_agent.logger") as log:
        result = handle_message(state, text, history=[], llm=llm, planner=planner or StubPlanner(),
                                today=TODAY, **options)
    result.warnings = log.warning.call_count
    return result


class DraftTests(SimpleTestCase):
    """handle_message: the reply when the LLM fails after the message was read."""

    def test_a_question_is_asked_with_the_text_of_the_code(self):
        state = TripState()
        llm = FakeLLM([extraction(origin="Berlin"), LLMQuotaExceeded("quota")])
        result = turn(state, "Ich will von Berlin weg", llm)
        self.assertEqual(result.reply, texts.QUESTIONS["destination"])
        self.assertTrue(result.used_draft)
        self.assertEqual(result.warnings, 1)
        # What the message said is in the state all the same.
        self.assertEqual(state.value("origin"), "Berlin")

    def test_search_results_come_with_the_list_and_the_question(self):
        state = complete_state()
        llm = FakeLLM([extraction(), LLMUnavailable("down"), LLMUnavailable("down")])
        result = turn(state, "passt", llm, StubPlanner(example("response_ok.json")))
        self.assertTrue(result.used_draft)
        self.assertEqual(result.result["status"], "ok")
        self.assertTrue(result.reply.startswith("Ich habe alles, was ich brauche: Berlin nach Lissabon"))
        # Prices and times never came from the LLM, so nothing is missing.
        self.assertIn("1. 98,00 € pro Person", result.reply)

    def test_a_rejected_value_is_still_explained(self):
        state = TripState()
        llm = FakeLLM([extraction(origin="Berlin", travelers=0), LLMTimeout("slow"), LLMTimeout("slow")])
        result = turn(state, "Von Berlin, wir sind 0 Leute", llm)
        self.assertTrue(result.used_draft)
        self.assertTrue(result.reply.startswith("Diese Angabe konnte ich nicht übernehmen: Anzahl der Reisenden."))
        self.assertIn("travelers", result.rejected)

    def test_a_working_llm_is_not_marked(self):
        llm = FakeLLM([extraction(origin="Berlin"), "Wohin soll es gehen?"])
        result = turn(TripState(), "Von Berlin", llm)
        self.assertEqual((result.reply, result.used_draft, result.warnings), ("Wohin soll es gehen?", False, 0))

    def test_a_failure_while_reading_the_message_still_fails(self):
        state = TripState()
        with self.assertRaises(LLMQuotaExceeded):
            turn(state, "Von Berlin", FakeLLM([LLMQuotaExceeded("quota")]))
        self.assertIsNone(state.value("origin"))


class ChatDraftTests(TestCase):
    """The same through the chat endpoint."""

    def setUp(self):
        self.client = APIClient()
        self.session = PlanningSession.objects.create(title="Chat")
        self.url = f"/api/v1/planning-sessions/{self.session.id}/messages/"
        patcher = patch("planning.views.PlannerClient", return_value=StubPlanner())
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("llm.base.logger", "agent.main_agent.logger", "planning.views.logger"):
            quiet = patch(name)
            quiet.start()
            self.addCleanup(quiet.stop)

    def send(self, llm, text):
        with patch("planning.views.get_llm_client", return_value=llm):
            return self.client.post(self.url, {"text": text}, format="json")

    def test_a_rate_limit_while_wording_the_reply_is_no_error_in_the_chat(self):
        llm = FakeLLM([extraction(origin="Berlin"), LLMQuotaExceeded("quota")])
        response = self.send(llm, "Von Berlin")
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["reply"]["content"], texts.QUESTIONS["destination"])
        self.assertEqual(body["trip_state"]["origin"]["value"], "Berlin")
        self.assertEqual(Message.objects.filter(session=self.session).count(), 2)

    def test_one_rate_limit_followed_by_an_answer_is_invisible(self):
        llm = FakeLLM(
            [LLMQuotaExceeded("quota"), extraction(origin="Berlin"), LLMQuotaExceeded("quota"), "Und wohin?"],
            rate_limit_wait_seconds=0.001,
        )
        response = self.send(llm, "Von Berlin")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["reply"]["content"], "Und wohin?")
        self.assertEqual(len(llm.calls), 4)

    def test_a_failure_while_reading_stores_nothing_and_can_be_sent_again(self):
        response = self.send(FakeLLM([LLMQuotaExceeded("quota")]), "Von Berlin")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "service_unavailable")
        self.assertEqual(Message.objects.filter(session=self.session).count(), 0)
        self.session.refresh_from_db()
        self.assertIsNone(TripState(self.session.trip_state).value("origin"))
        # The same message again, now that the LLM answers.
        response = self.send(FakeLLM([extraction(origin="Berlin"), "Und wohin?"]), "Von Berlin")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Message.objects.filter(session=self.session).count(), 2)


@override_settings(LLM_PROVIDER="offline")
class ConcurrentMessageTests(TransactionTestCase):
    """Two messages of one session at the same time (review of PR #59)."""

    def setUp(self):
        self.session = PlanningSession.objects.create(title="Chat")
        self.url = f"/api/v1/planning-sessions/{self.session.id}/messages/"
        for name in ("llm.base.logger",):
            quiet = patch(name)
            quiet.start()
            self.addCleanup(quiet.stop)

    def test_the_second_message_waits_and_sees_what_the_first_one_learned(self):
        inside, release = threading.Event(), threading.Event()
        order = []

        def slow_agent(state, text, **options):
            # The first message is held inside its turn, after it loaded the state.
            order.append(("start", text))
            if text == "Ich fliege von Berlin":
                inside.set()
                release.wait(timeout=10)
            result = handle_message(state, text, **options)
            order.append(("end", text))
            return result

        statuses = {}

        def post(text):
            try:
                response = APIClient().post(self.url, {"text": text}, format="json")
                statuses[text] = response.status_code
            finally:
                connection.close()

        with patch("planning.views.handle_message", slow_agent), \
                patch("planning.views.PlannerClient", return_value=StubPlanner()):
            first = threading.Thread(target=post, args=("Ich fliege von Berlin",))
            first.start()
            self.assertTrue(inside.wait(timeout=10))
            second = threading.Thread(target=post, args=("Ich will nach Lissabon",))
            second.start()
            # The second request must not get into its turn while the first holds the session.
            second.join(timeout=1.0)
            self.assertTrue(second.is_alive(), "the second message did not wait for the first")
            self.assertEqual(order, [("start", "Ich fliege von Berlin")])
            release.set()
            first.join(timeout=10)
            second.join(timeout=10)

        self.assertEqual(statuses, {"Ich fliege von Berlin": 201, "Ich will nach Lissabon": 201})
        self.assertEqual(order, [("start", "Ich fliege von Berlin"), ("end", "Ich fliege von Berlin"),
                                 ("start", "Ich will nach Lissabon"), ("end", "Ich will nach Lissabon")])
        self.session.refresh_from_db()
        state = TripState(self.session.trip_state)
        # Without the lock the second save would have dropped the origin (or the first the destination).
        self.assertEqual((state.value("origin"), state.value("destination")), ("Berlin", "Lissabon"))
        roles = list(Message.objects.filter(session=self.session).values_list("role", "content"))
        self.assertEqual([content for role, content in roles if role == "user"], ["Ich fliege von Berlin", "Ich will nach Lissabon"])

    def test_messages_of_different_sessions_do_not_wait_for_each_other(self):
        other = PlanningSession.objects.create(title="Other")
        inside, release = threading.Event(), threading.Event()

        def slow_agent(state, text, **options):
            if text == "Ich fliege von Berlin":
                inside.set()
                release.wait(timeout=10)
            return handle_message(state, text, **options)

        statuses = {}

        def post(url, text):
            try:
                statuses[text] = APIClient().post(url, {"text": text}, format="json").status_code
            finally:
                connection.close()

        with patch("planning.views.handle_message", slow_agent), \
                patch("planning.views.PlannerClient", return_value=StubPlanner()):
            first = threading.Thread(target=post, args=(self.url, "Ich fliege von Berlin"))
            first.start()
            self.assertTrue(inside.wait(timeout=10))
            second = threading.Thread(
                target=post, args=(f"/api/v1/planning-sessions/{other.id}/messages/", "Ich will nach Lissabon")
            )
            second.start()
            second.join(timeout=10)
            self.assertFalse(second.is_alive())
            self.assertEqual(statuses, {"Ich will nach Lissabon": 201})
            release.set()
            first.join(timeout=10)
        self.assertEqual(statuses, {"Ich will nach Lissabon": 201, "Ich fliege von Berlin": 201})


class ExplicitYearTests(SimpleTestCase):
    """Review of PR #59: a year the user wrote for the return is never moved (offline stand-in)."""

    today = datetime.date(2026, 11, 15)

    def read(self, text):
        data = extract(text, today=self.today)
        return data["departure_earliest"], data["return_earliest"]

    def test_a_return_without_a_year_is_the_next_such_date_after_the_departure(self):
        self.assertEqual(self.read("Am 20.12. nach Lissabon und am 05.01. zurück"), ("2026-12-20", "2027-01-05"))

    def test_a_written_year_stays_even_if_it_is_before_the_departure(self):
        # The date is wrong, and the trip state says so; guessing 2028 would hide the mistake.
        self.assertEqual(self.read("Am 20.12.2027 nach Lissabon und am 05.01.2027 zurück"),
                         ("2027-12-20", "2027-01-05"))
        self.assertEqual(self.read("Vom 20. Dezember 2027 bis 5. Januar 2027 nach Lissabon"),
                         ("2027-12-20", "2027-01-05"))

    def test_a_written_year_after_the_departure_is_untouched(self):
        self.assertEqual(self.read("Am 20.12.2026 nach Lissabon und am 05.01.2027 zurück"),
                         ("2026-12-20", "2027-01-05"))

    def test_the_trip_state_rejects_the_return_before_the_departure(self):
        state = TripState()
        rejected = state.apply({
            "origin": "Berlin", "destination": "Lissabon",
            "departure": {"earliest": "2027-12-20", "latest": "2027-12-20"},
            "return": {"earliest": "2027-01-05", "latest": "2027-01-05"},
        }, today=self.today)
        self.assertIn("return", rejected)
        self.assertIsNone(state.value("return"))
