"""One turn of the agentic mode with a scripted model and a fake MCP server: reproducible, no network."""

import dataclasses
import datetime

from django.test import SimpleTestCase

from agentic.limits import Limits
from agentic.orchestrator import AgentUnavailable, run_turn
from agentic.testing import RATE_LIMITED, SERVER_ERROR, HOTEL, FakeMcp, call, calls, routed, scripted

TODAY = datetime.date(2026, 12, 8)
LIMITS = Limits(deadline_seconds=60, max_model_calls=10, max_tool_calls=16, specialist_model_calls=4,
                specialist_tool_calls=3)
TRIP = {"task": "trip", "origin": "Berlin", "destination": "Lissabon", "departure_date": "2027-05-20",
        "return_date": "2027-05-24", "travelers": 2, "budget_eur": 1500, "accommodation": "wanted",
        "accommodation_wishes": "Hotel nahe Rua Augusta", "home_address": "Florastraße 10, Berlin"}


def brief_update(**fields):
    return call("BriefUpdate", **fields)


def turn(text, *script, brief=None, box=None, limits=LIMITS):
    box = box or FakeMcp()
    outcome = run_turn(text, brief=brief or {}, history=[], make_model=scripted(*script), box=box, limits=limits,
                       today=TODAY)
    return outcome, box


def flight_specialist(pick="F1", **extra):
    return [
        call("flight_specialist", task="Hin- und Rückflug Berlin–Lissabon"),
        call("search_flights", origin="Berlin", destination="Lissabon", departure_earliest="2027-05-20",
             return_earliest="2027-05-24"),
        call("FlightPick", status="found", flight_id=pick, reason="Früh am Ziel, günstig.", **extra),
    ]


def places_specialist(pick=("P1",)):
    return [
        call("places_specialist", task="Hotel nahe Rua Augusta, Lissabon"),
        call("find_location", query="Rua Augusta, Lissabon"),
        call("search_places", kind="accommodation", near_id="L1", category="hotel"),
        call("PlacePick", status="found", place_ids=list(pick), reason="Ein Hotel wenige Schritte entfernt."),
    ]


class CompleteTripTests(SimpleTestCase):
    def full_trip(self, summary="Früher Hinflug, Hotel do Chiado nahe der Rua Augusta, Taxi zu den Flughäfen.",
                  box=None):
        return turn(
            "Vom 20. bis 24. Mai zu zweit von Berlin nach Lissabon, Budget 1500 €, Hotel nahe Rua Augusta, "
            "wir wohnen in der Florastraße 10.",
            brief_update(**TRIP),
            *flight_specialist(),
            *places_specialist(),
            call("find_location", query="Florastraße 10, Berlin"),
            call("plan_door_to_door", flight_id="F1", home_id="L2", stay_id="P1"),
            call("PlanChoice", summary=summary, flight_id="F1", stay_id="P1", trip_id="R1"),
            box=box,
        )

    def test_plans_without_a_question_and_shows_only_verified_data(self):
        outcome, box = self.full_trip()
        self.assertEqual(outcome.kind, "proposal")
        proposal = outcome.proposal
        self.assertEqual([section["kind"] for section in proposal["sections"]],
                         ["access", "outbound", "egress", "stay", "return_access", "inbound", "return_egress"])
        stay = next(section for section in proposal["sections"] if section["kind"] == "stay")
        self.assertEqual(stay["place"]["name"], HOTEL["name"])
        self.assertIsNone(stay["price"])
        stay_line = next(line for line in outcome.text.splitlines() if line.startswith("UNTERKUNFT"))
        self.assertEqual(stay_line.count("Preis unbekannt"), 1)
        # Demo flights and estimated taxis are named; nothing is booked.
        self.assertEqual(proposal["flags"]["demo_data"], ["Hinflug", "Rückflug"])
        self.assertIn("Weg zum Flughafen", proposal["flags"]["estimates"])
        self.assertIn("nichts gebucht", proposal["booking"])
        self.assertEqual(proposal["summary_source"], "model")
        self.assertEqual(proposal["budget"]["status"], "unknown")
        self.assertIn("Unterkunft", proposal["costs"]["unpriced"])
        # The tools ran in this order, through the MCP server, and only the needed ones.
        self.assertEqual(box.names(), ["search_flights", "find_location", "search_places", "find_location",
                                       "plan_door_to_door"])
        self.assertEqual(outcome.run["specialist_calls"], 2)
        self.assertEqual(outcome.run["tool_calls"], 5)
        # Reading the message 1, orchestrator 5, flight specialist 2, places specialist 3.
        self.assertEqual(outcome.run["model_calls"], 11)

    def test_travellers_budget_and_flight_data_come_from_the_brief_and_the_registry(self):
        _, box = self.full_trip()
        sent = box.calls[-1]["args"]
        self.assertEqual(sent["travelers"], 2)
        self.assertEqual(sent["budget"], {"amount": 1500.0, "currency": "EUR", "basis": "trip_total"})
        self.assertEqual(sent["journey"]["id"], "out-early+back-1")
        self.assertEqual(sent["stay"]["latitude"], HOTEL["coordinates"]["latitude"])
        self.assertEqual(box.calls[0]["args"]["travelers"], 2)

    def test_a_summary_with_a_digit_is_replaced(self):
        # Prices, times and dates are shown from the data; the model's text has none, even correct ones.
        for summary in ("Alles zusammen nur 99 € und Abflug um 05:00.",       # invented
                        "Abflug um 06:40, der Hinflug kostet für zwei 240,00 €.",  # in the data
                        "Die Flüge kosten für zwei 500,00 €.",                 # a sum the model worked out
                        "Hin am 20. Mai, zurück am 24."):
            with self.subTest(summary):
                outcome, _ = self.full_trip(summary=summary)
                self.assertEqual(outcome.proposal["summary_source"], "code")
                self.assertNotEqual(outcome.proposal["summary"], summary)

    def test_a_summary_in_words_stays(self):
        summary = "Ein früher Direktflug nach Lissabon und ein zentrales Hotel; der Hotelpreis fehlt noch."
        outcome, _ = self.full_trip(summary=summary)
        self.assertEqual((outcome.proposal["summary_source"], outcome.proposal["summary"]), ("model", summary))

    def test_a_summary_that_calls_an_unchecked_budget_kept_is_replaced(self):
        # Live, Gemini wrote this while the hotel had no price (budget check: unknown).
        outcome, _ = self.full_trip(summary="Flüge und Hotel stehen. Das Gesamtbudget wird eingehalten, "
                                            "wobei die Kosten für die Unterkunft noch offen sind.")
        self.assertEqual(outcome.proposal["budget"]["status"], "unknown")
        self.assertEqual(outcome.proposal["summary_source"], "code")

    def test_a_summary_that_says_the_budget_is_not_certain_yet_stays(self):
        outcome, _ = self.full_trip(summary="Ob das Budget passt, ist noch nicht sicher: Der Hotelpreis fehlt.")
        self.assertEqual(outcome.proposal["summary_source"], "model")

    def test_budget_wording_in_doubt_gets_the_codes_sentence(self):
        outcome, _ = self.full_trip(summary="Ob das Budget reicht, ist noch offen: Der Hotelpreis fehlt.")
        self.assertEqual(outcome.proposal["summary_source"], "code")


class ParallelTests(SimpleTestCase):
    """Gemini asks for several tools at once; LangGraph then runs them in threads."""

    def test_two_specialists_at_once_each_keep_their_own_results(self):
        box = FakeMcp(together={"search_flights", "find_location"})
        outcome = run_turn(
            "x", brief={}, history=[], box=box, limits=LIMITS, today=TODAY,
            make_model=routed(
                main=[
                    brief_update(**TRIP),
                    calls(("flight_specialist", {"task": "Flüge Berlin–Lissabon"}),
                          ("places_specialist", {"task": "Hotel nahe Rua Augusta"})),
                    call("find_location", query="Florastraße 10, Berlin"),
                    call("plan_door_to_door", flight_id="F1", home_id="L2", stay_id="P1"),
                    call("PlanChoice", summary="Früher Hinflug und Hotel do Chiado.", flight_id="F1", stay_id="P1",
                         trip_id="R1"),
                ],
                flights=flight_specialist()[1:],
                places=places_specialist()[1:],
            ),
        )
        # Both specialists started their first search before either went on (FakeMcp's barrier).
        runs = {run["agent"]: run for run in outcome.run["agents"]}
        self.assertEqual((runs["flight_specialist"]["pick"], runs["flight_specialist"]["fallback"]), ("F1", False))
        self.assertEqual((runs["places_specialist"]["pick"], runs["places_specialist"]["fallback"]), (["P1"], False))
        self.assertEqual((runs["flight_specialist"]["model_calls"], runs["flight_specialist"]["tool_calls"]), (2, 1))
        self.assertEqual((runs["places_specialist"]["model_calls"], runs["places_specialist"]["tool_calls"]), (3, 2))
        self.assertEqual(outcome.run["tool_calls"], 5)
        self.assertEqual(outcome.run["model_calls"], 1 + 4 + 2 + 3)
        stay = next(section for section in outcome.proposal["sections"] if section["kind"] == "stay")
        self.assertEqual(stay["place"]["name"], HOTEL["name"])

    def test_coordinates_of_the_stand_in_geocoder_are_marked(self):
        outcome, _ = turn(
            "x", brief_update(task="local_way", local_from="Rua Augusta 10, Lissabon", local_to="Flughafen Lissabon",
                              local_time="2027-06-12T12:00", local_time_is_arrival=True),
            call("find_location", query="Rua Augusta 10, Lissabon"),
            call("find_location", query="Flughafen Lissabon"),
            call("taxi_estimate", origin_id="L1", destination_id="L2", arrive_by="2027-06-12T12:00:00+01:00"),
            call("PlanChoice", summary="Mit dem Taxi.", way_ids=["X1"]),
            box=FakeMcp(stand_in=True),
        )
        self.assertIn("Adressen: Ersatz-Adresssuche, Koordinaten und Wege nur ungefähr",
                      outcome.proposal["flags"]["demo_data"])

    def test_stand_in_coordinates_that_no_result_uses_are_not_flagged(self):
        outcome, _ = turn(
            "x", brief_update(**TRIP),
            call("find_location", query="Berlin"),
            call("flight_specialist", task="Flüge"),
            call("search_flights", origin="Berlin", destination="Lissabon", departure_earliest="2027-05-20"),
            call("FlightPick", status="no_results", reason="Nichts."),
            call("PlanChoice", summary="Keine Flüge gefunden."),
            box=FakeMcp(stand_in=True, empty={"search_flights"}),
        )
        self.assertEqual(outcome.proposal["flags"]["demo_data"], [])


class GuardTests(SimpleTestCase):
    def test_a_city_is_not_taken_as_the_home_address(self):
        brief = {**TRIP, "home_address": None, "accommodation": "not_needed", "accommodation_wishes": None}
        outcome, box = turn(
            "x", brief_update(**brief),
            *flight_specialist(),
            call("find_location", query="Berlin"),
            call("plan_door_to_door", flight_id="F1", home_id="L1"),
            call("PlanChoice", summary="Flüge.", flight_id="F1", trip_id="R1"),
        )
        self.assertIsNone(box.calls[-1]["args"]["home"])
        flags = outcome.proposal["flags"]
        self.assertIn("Weg zum Flughafen: Startadresse fehlt", flags["missing"])
        # Without accommodation the ways at the destination are left out on purpose, not missing.
        self.assertEqual(flags["not_planned"], ["Weg vom Flughafen zur Unterkunft", "Unterkunft",
                                                "Weg von der Unterkunft zum Flughafen"])
        self.assertFalse([item for item in flags["missing"] if "Unterkunft" in item])
        self.assertIn("Nicht geplant (ohne Unterkunft)", outcome.text)


class QuestionTests(SimpleTestCase):
    def test_missing_data_is_asked_at_once_and_the_next_message_continues(self):
        first, box = turn("Ich will nach Lissabon", brief_update(task="trip", destination="Lissabon"))
        self.assertEqual(first.kind, "questions")
        self.assertEqual([item["field"] for item in first.questions],
                         ["origin", "departure_date", "return", "travelers"])
        self.assertIn("in einer Nachricht", first.text)
        self.assertEqual((box.calls, first.run["model_calls"]), ([], 1))

        second, box = turn(
            "Ab Berlin, 20. bis 24. Mai 2027, zu zweit",
            brief_update(origin="Berlin", departure_date="2027-05-20", return_date="2027-05-24", travelers=2),
            *flight_specialist(),
            call("plan_door_to_door", flight_id="F1"),
            call("PlanChoice", summary="Hin- und Rückflug, Wege und Unterkunft fehlen noch.", flight_id="F1",
                 trip_id="R1"),
            brief=first.brief,
        )
        self.assertEqual(second.kind, "proposal")
        self.assertEqual(second.brief["destination"], "Lissabon")
        self.assertIn("Weg zum Flughafen: Startadresse fehlt", second.proposal["flags"]["missing"])

    def test_a_date_in_the_past_is_asked_again(self):
        outcome, _ = turn("Berlin nach Lissabon am 1.3., nur hin, allein", brief_update(
            task="trip", origin="Berlin", destination="Lissabon", departure_date="2026-03-01", one_way=True,
            travelers=1))
        self.assertEqual([item["field"] for item in outcome.questions], ["departure_date"])
        self.assertIn("Vergangenheit", outcome.text)


class OtherRequestTests(SimpleTestCase):
    def test_a_local_way_uses_only_geocoding_timetable_and_taxi(self):
        outcome, box = turn(
            "Wie komme ich am 12.06.2027 um 12 Uhr vom Hotel in der Rua Augusta 10 zum Flughafen Lissabon?",
            brief_update(task="local_way", local_from="Rua Augusta 10, Lissabon", local_to="Flughafen Lissabon",
                         local_time="2027-06-12T12:00", local_time_is_arrival=True),
            call("find_location", query="Rua Augusta 10, Lissabon"),
            call("find_location", query="Flughafen Lissabon"),
            call("transit_connections", origin_id="L1", destination_id="L2", arrive_by="2027-06-12T12:00:00+01:00"),
            call("taxi_estimate", origin_id="L1", destination_id="L2", arrive_by="2027-06-12T12:00:00+01:00"),
            call("PlanChoice", summary="Mit der Metro oder dem Taxi.", way_ids=["T1", "X1"]),
        )
        self.assertEqual(box.names(), ["find_location", "find_location", "transit_connections", "taxi_estimate"])
        self.assertEqual(outcome.run["specialist_calls"], 0)
        self.assertEqual([way["mode"] for way in outcome.proposal["ways"]], ["transit", "taxi"])
        self.assertEqual(outcome.proposal["flags"]["estimates"], ["Taxi (geschätzt)"])
        self.assertIsNone(outcome.proposal["ways"][0]["price"])

    def test_no_flights_found_is_named(self):
        outcome, box = turn(
            "x", brief_update(**TRIP),
            call("flight_specialist", task="Flüge"),
            call("search_flights", origin="Berlin", destination="Lissabon", departure_earliest="2027-05-20"),
            call("FlightPick", status="no_results", reason="Keine Flüge an diesem Tag."),
            call("PlanChoice", summary="Für diese Tage habe ich keine Flüge gefunden.",
                 open_points=["Andere Reisetage versuchen"]),
            box=FakeMcp(empty={"search_flights"}),
        )
        flags = outcome.proposal["flags"]
        self.assertIn("Flug: keine passende Option gefunden", flags["missing"])
        self.assertEqual(flags["not_found"], ["Flugsuche"])
        self.assertEqual(outcome.proposal["sections"], [])
        self.assertEqual(outcome.proposal["open_points"], ["Andere Reisetage versuchen"])

    def test_a_service_outage_is_named_not_hidden(self):
        outcome, box = turn(
            "x", brief_update(**TRIP),
            *flight_specialist(),
            call("places_specialist", task="Hotel"),
            call("find_location", query="Rua Augusta"),
            call("search_places", kind="accommodation", near_id="L1"),
            call("search_places", kind="accommodation", near_id="L1", category="hotel"),
            call("PlacePick", status="unavailable", reason="Die Ortssuche antwortet nicht."),
            call("plan_door_to_door", flight_id="F1"),
            call("PlanChoice", summary="Flüge gefunden; die Unterkunftssuche war nicht erreichbar.", flight_id="F1",
                 trip_id="R1"),
            box=FakeMcp(down={"search_places"}),
        )
        flags = outcome.proposal["flags"]
        self.assertEqual(flags["unavailable"], ["Ortssuche: search_places cannot be reached right now."])
        # A tool that did not answer is not asked again in the same turn.
        self.assertEqual(box.names().count("search_places"), 1)
        self.assertIn("Unterkunft: keine passende gefunden", flags["missing"])
        self.assertIn("Nicht erreichbar: Ortssuche", outcome.text)


class LimitTests(SimpleTestCase):
    def test_an_id_the_specialist_did_not_find_is_not_taken(self):
        outcome, _ = turn(
            "x", brief_update(**{**TRIP, "accommodation": None, "accommodation_wishes": None}),
            *flight_specialist(pick="F9"),
            call("plan_door_to_door", flight_id="F1"),
            call("PlanChoice", summary="Flüge.", flight_id="F1", trip_id="R1"),
        )
        run = outcome.run["agents"][0]
        self.assertEqual((run["agent"], run["pick"], run["fallback"]), ("flight_specialist", "F1", True))

    def test_the_time_budget_ends_the_turn_with_what_was_found(self):
        outcome, box = turn("x", brief_update(**TRIP), limits=dataclasses.replace(LIMITS, deadline_seconds=0))
        self.assertEqual(box.calls, [])
        self.assertIn("deadline", outcome.run["stops"])
        self.assertIn("Planung nicht abgeschlossen: Zeitbudget aufgebraucht.", outcome.proposal["flags"]["missing"])

    def test_the_tool_call_limit_is_kept(self):
        outcome, box = turn(
            "x", brief_update(**{**TRIP, "accommodation": None, "accommodation_wishes": None}),
            *flight_specialist(),
            call("plan_door_to_door", flight_id="F1"),
            call("PlanChoice", summary="Flüge.", flight_id="F1"),
            limits=dataclasses.replace(LIMITS, max_tool_calls=1),
        )
        self.assertEqual(box.names(), ["search_flights"])
        self.assertIn("tool_calls", outcome.run["stops"])
        # Without the route calculator the flights are shown, and the ways are named as missing.
        self.assertEqual([section["kind"] for section in outcome.proposal["sections"]], ["outbound", "inbound"])
        self.assertIn("Wege zu und von den Flughäfen: nicht berechnet", outcome.proposal["flags"]["missing"])

    def test_the_code_plans_door_to_door_if_the_orchestrator_did_not(self):
        outcome, box = turn(
            "x", brief_update(**{**TRIP, "accommodation": None, "accommodation_wishes": None}),
            *flight_specialist(),
            call("PlanChoice", summary="Flüge gewählt.", flight_id="F1"),
        )
        self.assertEqual(box.names(), ["search_flights", "plan_door_to_door"])
        self.assertEqual(outcome.proposal["completed_by_code"], ["plan_door_to_door"])
        self.assertEqual(outcome.proposal["sections"][0]["kind"], "outbound")

    def test_a_rate_limited_model_call_is_repeated(self):
        quick = dataclasses.replace(LIMITS, retry_delay_seconds=0)
        outcome, box = turn(
            "x", RATE_LIMITED, brief_update(**{**TRIP, "accommodation": None, "accommodation_wishes": None}),
            RATE_LIMITED, *flight_specialist(),
            call("plan_door_to_door", flight_id="F1"),
            call("PlanChoice", summary="Flüge.", flight_id="F1", trip_id="R1"),
            limits=quick,
        )
        self.assertEqual(outcome.run["model_retries"], 2)
        self.assertEqual(box.names(), ["search_flights", "plan_door_to_door"])
        # Reading the message and the orchestrator's first call were each refused once, then went through.
        self.assertEqual(outcome.run["stops"], [])
        self.assertEqual([section["kind"] for section in outcome.proposal["sections"]], ["outbound", "inbound"])

    def test_a_model_call_that_failed_on_the_providers_side_is_repeated(self):
        # Live, Gemini once answered the orchestrator's last call with 504 DEADLINE_EXCEEDED.
        quick = dataclasses.replace(LIMITS, retry_delay_seconds=0)
        outcome, box = turn(
            "x", SERVER_ERROR, brief_update(**{**TRIP, "accommodation": None, "accommodation_wishes": None}),
            *flight_specialist(),
            call("plan_door_to_door", flight_id="F1"),
            SERVER_ERROR, call("PlanChoice", summary="Flüge.", flight_id="F1", trip_id="R1"),
            limits=quick,
        )
        self.assertEqual(outcome.run["model_retries"], 2)
        self.assertEqual(box.names(), ["search_flights", "plan_door_to_door"])
        self.assertEqual(outcome.run["stops"], [])

    def test_what_was_found_is_shown_when_the_provider_keeps_failing(self):
        quick = dataclasses.replace(LIMITS, retry_delay_seconds=0)
        with self.assertLogs("agentic.orchestrator", "WARNING"):
            outcome, _ = turn(
                "x", brief_update(**{**TRIP, "accommodation": None, "accommodation_wishes": None}),
                *flight_specialist(),
                call("plan_door_to_door", flight_id="F1"),
                SERVER_ERROR, SERVER_ERROR, SERVER_ERROR,
                limits=quick,
            )
        self.assertEqual(outcome.run["model_retries"], 2)
        self.assertIn("error:orchestrator", outcome.run["stops"])
        self.assertIn("Planung unterbrochen: Das Sprachmodell hat nicht mehr geantwortet.",
                      outcome.proposal["flags"]["missing"])
        self.assertIn("outbound", [section["kind"] for section in outcome.proposal["sections"]])

    def test_reading_the_message_gives_up_after_the_retries(self):
        quick = dataclasses.replace(LIMITS, retry_delay_seconds=0)
        with self.assertRaises(AgentUnavailable) as raised, self.assertLogs("agentic.orchestrator", "WARNING"):
            turn("x", SERVER_ERROR, SERVER_ERROR, SERVER_ERROR, limits=quick)
        self.assertIn("nicht geantwortet", str(raised.exception))
        self.assertNotIn("Rate-Limit", str(raised.exception))

    def test_no_retry_when_the_time_budget_has_no_room_for_a_whole_call(self):
        tight = dataclasses.replace(LIMITS, retry_delay_seconds=0, deadline_seconds=10, model_timeout_seconds=30)
        with self.assertRaises(AgentUnavailable) as raised, self.assertLogs("agentic.orchestrator", "WARNING"):
            turn("x", RATE_LIMITED, limits=tight)
        self.assertIn("Rate-Limit", str(raised.exception))

    def test_a_model_that_fails_while_reading_makes_the_mode_unavailable(self):
        # An empty script: the first model call fails.
        with self.assertRaises(AgentUnavailable), self.assertLogs("agentic.orchestrator", "WARNING"):
            run_turn("x", brief={}, history=[], make_model=scripted(), box=FakeMcp(), limits=LIMITS, today=TODAY)
