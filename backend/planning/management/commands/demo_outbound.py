"""Run the conversation from the search to the accommodation and print it.

    python manage.py demo_outbound
    python manage.py demo_outbound --date 2026-12-13 --home "Alexanderplatz 1" --taxi

It uses the stack as it is configured: the LLM of LLM_PROVIDER and the Journey
Planner of JOURNEY_PLANNER_URL with its data sources. It prints every message,
every order to the planner and the stored trip at the end. The planning
session it creates stays in the database, so the trip can be looked at.
"""

import datetime
import json

from django.core.management.base import BaseCommand, CommandError
from rest_framework.test import APIClient

from agent.planner_client import PlannerClient


class Command(BaseCommand):
    help = "Runs a sample conversation from the flight search to the accommodation."

    def add_arguments(self, parser):
        default_date = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()
        parser.add_argument("--origin", default="Berlin")
        parser.add_argument("--destination", default="Lissabon")
        parser.add_argument("--date", default=default_date, help="YYYY-MM-DD, default in 30 days")
        parser.add_argument("--option", type=int, default=1, help="number of the connection to pick")
        parser.add_argument("--home", default="Alexanderplatz 1, Berlin")
        parser.add_argument("--stay", default="Rua Augusta 100, Lissabon")
        parser.add_argument("--taxi", action="store_true", help="take a taxi to the airport")

    def handle(self, *args, **options):
        self._watch_planner()
        # HTTP_HOST: the test client's default host is not in ALLOWED_HOSTS.
        client = APIClient(HTTP_HOST="localhost")
        created = client.post("/api/v1/planning-sessions/", {"title": "Demo outbound"}, format="json")
        if created.status_code != 201:
            raise CommandError(f"Could not create a session: {created.content!r}")
        base = f"/api/v1/planning-sessions/{created.json()['id']}"
        self.stdout.write(f"Session {created.json()['id']}\n")

        day = datetime.date.fromisoformat(options["date"]).strftime("%d.%m.%Y")
        messages = [
            f"Ich will am {day} alleine von {options['origin']} nach {options['destination']}, "
            "nur Hinflug",
            f"Ich nehme Nummer {options['option']}",
            f"Ich wohne in der {options['home']}" + (" und nehme ein Taxi" if options["taxi"] else ""),
            f"Mein Hotel ist in der {options['stay']}",
        ]
        for text in messages:
            self.stdout.write(self.style.MIGRATE_HEADING(f"\nUser:  {text}"))
            response = client.post(f"{base}/messages/", {"text": text}, format="json")
            if response.status_code != 201:
                raise CommandError(f"Message failed ({response.status_code}): {response.content!r}")
            self.stdout.write("Agent: " + response.json()["reply"]["content"].replace("\n", "\n       "))

        trip = client.get(f"{base}/itinerary/").json()
        self.stdout.write(self.style.MIGRATE_HEADING("\nStored trip (GET …/itinerary/):"))
        self.stdout.write(f"  {trip['title']} · status {trip['status']}")
        for role, place in trip["places"].items():
            if place:
                self.stdout.write(f"  {role}: {place['label']} ({place['latitude']}, {place['longitude']})")
        for route in trip["routes"]:
            price = route["price"]
            self.stdout.write(
                f"  {route['kind']:<7} {route['mode']:<8} {route['departure'][11:16]}–{route['arrival'][11:16]}"
                f"  source {route['source']}{' (estimate)' if route['is_estimate'] else ''}"
                + (f"  {price['amount']} {price['currency']} {price['basis']}" if price else "")
            )
            for leg in route["legs"]:
                self.stdout.write(
                    f"      {leg['departure'][11:16]} {leg['mode']:<8} {leg['number'] or '':<8} "
                    f"{leg['origin']['name']} → {leg['destination']['name']} "
                    f"({len(leg['geometry'])} map points)"
                )
        self.stdout.write(f"  total: {json.dumps(trip['total_price'], ensure_ascii=False)}")

    def _watch_planner(self):
        """Print every order the backend sends to the Journey Planner."""
        out = self.stdout

        def watched(name, describe):
            original = getattr(PlannerClient, name)

            def call(client, *args, **kwargs):
                out.write(f"   → Planner {describe(*args, **kwargs)}")
                return original(client, *args, **kwargs)

            setattr(PlannerClient, name, call)

        watched("plan", lambda request: (
            f"POST /plan         {request['origin']} → {request['destination']}, "
            f"{request['departure']['earliest']}"
        ))
        watched("geocode", lambda query, near=None: f"POST /geocode      {query!r} near {near}")
        watched("local_routes", lambda origin, destination, **options: (
            f"POST /local-route  {origin['label']} → {destination['label']}, "
            + ", ".join(f"{key}={value}" for key, value in options.items() if value)
        ))
