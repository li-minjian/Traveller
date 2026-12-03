"""Tests for the ways as clickable answers, and for walking as a means of transport.

The ways the planner offers come with a reply as data (`reply.choices`), so
the chat can show them as a question with answers to click. A click is sent
as `fields.way_choices` and counts like "Variante 2" or "Taxi" said in words.

No LLM and no Journey Planner: the rule-based OfflineLLM reads the messages,
the planner is the stub of the door-to-door tests.
"""

from django.test import SimpleTestCase, override_settings

from agent import door_to_door, texts
from agent.test_day_ways import HOME, HOTEL, Conversation
from agent.test_door_to_door import DoorPlanner
from llm.offline import extract
from planning.itinerary import shift


class NearPlanner(DoorPlanner):
    """A planner for a hotel next to the airport: a short walk, a taxi, no timetable connection."""

    def local_routes(self, origin, destination, *, arrive_by=None, depart_after=None, mode="transit"):
        if "Rua Augusta" not in origin["label"] + destination["label"] or mode == "auto":
            return super().local_routes(origin, destination, arrive_by=arrive_by, depart_after=depart_after, mode=mode)
        self.ways.append({"origin": origin, "destination": destination, "arrive_by": arrive_by,
                          "depart_after": depart_after, "mode": mode})

        def way(kind, minutes, estimate):
            start = shift(arrive_by, -minutes) if arrive_by else depart_after
            end = arrive_by or shift(depart_after, minutes)
            taxi = kind == "taxi"
            return {
                "mode": kind, "transfers": 0, "walk_minutes": 0 if taxi else minutes,
                "departure": start, "arrival": end, "duration_minutes": minutes,
                "is_estimate": estimate, "source": "estimate" if estimate else "transitous",
                "legs": [{
                    "mode": kind, "vehicle": None,
                    "origin": {"name": origin["label"], "latitude": origin["latitude"], "longitude": origin["longitude"]},
                    "destination": {"name": destination["label"], "latitude": destination["latitude"],
                                    "longitude": destination["longitude"]},
                    "departure": start, "arrival": end, "line": None, "operator": None, "distance_km": 0.6,
                    "price": {"amount": 6.0, "currency": "EUR", "basis": "trip_total"} if taxi else None,
                    "is_price_estimate": taxi, "geometry": [[origin["latitude"], origin["longitude"]],
                                                            [destination["latitude"], destination["longitude"]]],
                }],
            }

        options = [way("walk", 8, False), way("taxi", 10, True)]
        # Nothing chosen: the planner plans the walk. Asked for by name: that one.
        return next((option for option in options if option["mode"] == mode), options[0]), options


@override_settings(LLM_PROVIDER="offline")
class ChoiceTests(Conversation):
    with_hotel = False

    def test_fresh_ways_come_as_questions_with_answers_to_click(self):
        reply = self.say(HOME)
        to_airport, back_home = reply["choices"]
        self.assertEqual((to_airport["kind"], to_airport["title"]), ("access", "Wie möchtest du zum Flughafen kommen?"))
        self.assertEqual(back_home["title"], "Wie möchtest du am 27.05. vom Flughafen nach Hause kommen?")
        self.assertEqual([(option["key"], option["mode"], option["chosen"]) for option in to_airport["options"]], [
            ("option:1", "transit", True), ("option:2", "transit", False), ("mode:taxi", "taxi", False),
        ])
        self.assertEqual(to_airport["options"][0]["label"], "03:15–04:00 Uhr · 45 min · ohne Umstieg · S9")
        self.assertEqual(to_airport["options"][2]["label"],
                         "Taxi: 03:30–04:00 Uhr · 30 min · etwa 61,00 € insgesamt (geschätzt)")
        # The honest advice comes with the question it belongs to: the night ride, not the afternoon.
        self.assertIn("mitten in der Nacht", to_airport["advice"])
        self.assertIsNone(back_home["advice"])
        # The same is stored with the message, so a reload shows it again.
        stored = self.client.get(self.url).json()["results"][-1]
        self.assertEqual(stored["choices"], reply["choices"])

    def test_a_reply_without_fresh_ways_has_no_choices(self):
        self.say(HOME)
        for text in ("Danke!", "Lieber mit dem Taxi zum Flughafen"):
            self.assertIsNone(self.say(text)["choices"])

    def test_clicks_change_several_ways_at_once_and_are_confirmed(self):
        self.say(HOME)
        self.planner.ways.clear()
        reply = self.say(way_choices={"access": "option:2", "return_egress": "mode:taxi"})
        # What was chosen comes back as the confirmation, no new request to the planner.
        self.assertIn("Weg zum Flughafen (Bahn und Bus): 03:00–04:00 Uhr, 1 h 00 min", reply["content"])
        self.assertIn("Rückweg nach Hause (Taxi): am 27.05. 16:05–16:35 Uhr, 30 min, etwa 61,00 € insgesamt", reply["content"])
        self.assertIn("In Berlin: Taxi Berlin, Tel. 030 20 20 20", reply["content"])
        self.assertEqual(self.planner.ways, [])
        routes = {route["kind"]: route for route in self.plan()["routes"]}
        self.assertEqual([leg["number"] for leg in routes["access"]["legs"]], ["M4", "RE8"])
        self.assertEqual(routes["return_egress"]["mode"], "taxi")
        self.assertEqual(self.plan()["modes"]["return_egress"], "taxi")

    def test_a_click_is_in_the_chat_as_a_sentence_of_the_user(self):
        self.say(HOME)
        body = self.post(way_choices={"access": "option:2", "return_egress": "mode:taxi"}).json()
        self.assertEqual(
            body["user_message"]["content"],
            "Zum Flughafen nehme ich Möglichkeit 2. Für den Rückweg nach Hause nehme ich ein Taxi.",
        )
        body = self.post(way_choices={"access": "mode:transit"}).json()
        self.assertEqual(body["user_message"]["content"], "Zum Flughafen fahre ich mit Bahn und Bus.")
        # Stored like any other message: a reload shows the same conversation.
        stored = [message["content"] for message in self.client.get(self.url).json()["results"]]
        self.assertEqual(stored[-2], "Zum Flughafen fahre ich mit Bahn und Bus.")

    def test_the_sentence_for_every_way_and_every_answer(self):
        self.assertEqual(door_to_door.click_text({"egress": "mode:walk"}), "Zur Unterkunft gehe ich zu Fuß.")
        self.assertEqual(
            door_to_door.click_text({"return_access": "mode:taxi"}),
            "Für den Rückweg zum Flughafen nehme ich ein Taxi.",
        )
        self.assertEqual(door_to_door.click_text({"access": "mode:car"}), "Zum Flughafen fahre ich mit dem Auto.")
        # Nothing clicked, or something that is no way: no sentence.
        self.assertEqual(door_to_door.click_text(None), "")
        self.assertEqual(door_to_door.click_text({"somewhere": "mode:taxi"}), "")

    def test_a_click_together_with_a_message(self):
        self.say(HOME)
        reply = self.say(HOTEL, way_choices={"access": "mode:taxi"})
        self.assertIn("Weg zum Flughafen (Taxi)", reply["content"])
        self.assertIn("Unterkunft: Rua Augusta 10, 1100-053 Lisboa", reply["content"])

    def test_wrong_clicks_are_rejected_as_a_whole(self):
        self.say(HOME)
        before = self.plan()
        for clicked in ({"access": "option:x"}, {"flight": "option:1"}, {"egress": "mode:car"}, {}, "taxi",
                        {"access": "option:1", "egress": "mode:bike"}):
            with self.subTest(clicked=clicked):
                response = self.post(way_choices=clicked)
                self.assertEqual(response.status_code, 400)
                self.assertIn("way_choices", response.json()["error"]["fields"]["fields"])
        self.assertEqual(self.plan(), before)

    def test_a_number_that_is_not_offered_is_explained(self):
        self.say(HOME)
        reply = self.say(way_choices={"access": "option:9"})
        self.assertIn("Auswahl des Wegs zum Flughafen", reply["content"])
        self.assertEqual(self.plan()["routes"][0]["legs"][0]["number"], "S9")


@override_settings(LLM_PROVIDER="offline")
class WalkTests(Conversation):
    """A hotel next to the airport: the walk is planned, the taxi only offered."""

    with_hotel = False

    def setUp(self):
        super().setUp()
        near = NearPlanner()
        near.found, near.requests, near.answers = self.planner.found, self.planner.requests, self.planner.answers
        # The session of the test goes on with the planner that knows the short walk.
        self.planner.local_routes = near.local_routes
        self.planner.ways = near.ways
        self.say(HOME)

    def test_the_walk_is_planned_and_nobody_gets_a_taxi_they_did_not_ask_for(self):
        reply = self.say(HOTEL)
        self.assertIn(
            "Zur Unterkunft gibt es diese Möglichkeiten:\n"
            "   Zu Fuß: 13:50–13:58 Uhr · 8 min\n"
            "   Taxi: 13:50–14:00 Uhr · 10 min · etwa 6,00 € insgesamt (geschätzt)\n"
            "Eingeplant ist der Fußweg, weil er kurz ist. Sag „Taxi“, wenn du es anders möchtest.",
            reply["content"],
        )
        routes = {route["kind"]: route for route in self.plan()["routes"]}
        self.assertEqual((routes["egress"]["mode"], routes["egress"]["is_estimate"], routes["egress"]["price"]),
                         ("walk", False, None))
        self.assertEqual(routes["return_access"]["mode"], "walk")
        self.assertEqual(routes["egress"]["legs"][0]["mode"], "walk")
        # No advice to take a taxi for an eight-minute walk, also at night.
        self.assertNotIn("Ehrlich gesagt", reply["content"].split("Zur Unterkunft")[1])
        self.assertEqual(self.plan()["modes"]["egress"], "walk")
        # The choices offer both, the walk marked.
        egress = next(choice for choice in reply["choices"] if choice["kind"] == "egress")
        self.assertEqual([(option["key"], option["chosen"]) for option in egress["options"]],
                         [("mode:walk", True), ("mode:taxi", False)])
        self.assertEqual(egress["options"][0]["label"], "Zu Fuß: 13:50–13:58 Uhr · 8 min")
        # A walk costs nothing: it is not listed as a way without a price... it has none, like transit.
        self.assertIn("egress", self.plan()["total_price"]["unpriced"])

    def test_the_taxi_can_be_chosen_and_taken_back(self):
        self.say(HOTEL)
        reply = self.say(way_choices={"egress": "mode:taxi"})
        self.assertIn("Weg zur Unterkunft (Taxi): 13:50–14:00 Uhr, 10 min, etwa 6,00 € insgesamt (geschätzt)", reply["content"])
        self.assertEqual(self.plan()["modes"]["egress"], "taxi")
        reply = self.say("Zur Unterkunft gehe ich doch zu Fuß")
        self.assertIn("Weg zur Unterkunft (Zu Fuß): 13:50–13:58 Uhr, 8 min", reply["content"])
        self.assertEqual(self.plan()["modes"]["egress"], "walk")

    def test_another_accommodation_lets_the_planner_decide_again(self):
        self.say(HOTEL)
        self.assertEqual(self.plan()["modes"]["egress"], "walk")
        self.planner.ways.clear()
        self.say("Mein Hotel ist in der Avenida da Liberdade 1 in Lissabon")
        # The new address is asked for without a wish: not as a walk that only fitted the old one.
        # (The stub finds every address in Lisbon at the same point, so the answer is the walk again.)
        self.assertEqual({way["mode"] for way in self.planner.ways}, {"transit"})


class WayAnswerTests(SimpleTestCase):
    def test_clicks_become_the_same_answers_as_words(self):
        self.assertEqual(door_to_door.way_answers({"access": "option:2", "return_access": "mode:walk"}),
                         {"access_option": 2, "return_access_mode": "walk"})
        self.assertEqual(door_to_door.way_answers({"egress": "mode:car"}), {})
        self.assertEqual(door_to_door.way_answers(None), {})
        self.assertEqual(door_to_door.way_answers({"main": "option:1", "access": "walk"}), {})

    def test_words_for_walking(self):
        for text, expected in (
            ("Zum Flughafen gehe ich zu Fuß", {"access_mode": "walk"}),
            ("Zur Unterkunft laufe ich", {"egress_mode": "walk"}),
            ("Für den Rückweg zum Flughafen gehe ich zu Fuß", {"return_access_mode": "walk"}),
        ):
            with self.subTest(text=text):
                self.assertEqual(door_to_door.extras(extract(text)), expected)

    def test_the_question_names_the_day_of_the_way_back(self):
        route = {"departure": "2026-12-13T08:54:00+01:00"}
        self.assertEqual(texts.choice_question("return_access", route), "Wie möchtest du am 13.12. zurück zum Flughafen kommen?")
        self.assertEqual(texts.choice_question("egress", route), "Wie möchtest du vom Flughafen zur Unterkunft kommen?")
