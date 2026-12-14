import uuid

from django.db import models


class PlanningSession(models.Model):
    """A travel planning session; later anchor for trip state and chat history."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    browser_owner = models.UUIDField(null=True, editable=False)
    title = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    # Known trip data with provenance; read and written via planning.trip_state.
    trip_state = models.JSONField(default=dict, blank=True)
    # How the user gets to the departure airport and on to the accommodation:
    # "transit", "taxi" or "car". Read and written via planning.itinerary.
    access_mode = models.CharField(max_length=10, default="transit", db_default="transit")
    egress_mode = models.CharField(max_length=10, default="transit", db_default="transit")
    # The same for the way back: accommodation -> airport, airport -> home.
    return_access_mode = models.CharField(max_length=10, default="transit", db_default="transit")
    return_egress_mode = models.CharField(max_length=10, default="transit", db_default="transit")
    # The ways the user can choose from for the chosen flight and addresses:
    # {"access": [route, …], "egress": [route, …], …}, routes as in planning.itinerary.
    way_options = models.JSONField(default=dict, db_default={}, blank=True)
    # The ways between the entries of a day at the destination:
    # {"2026-12-14": [way, …]}, see planning.itinerary.
    day_ways = models.JSONField(default=dict, db_default={}, blank=True)
    # The entry of a day the agent just asked the time for: {"date", "title"}.
    # Only the very next message can answer it; otherwise null.
    awaiting_time = models.JSONField(null=True, blank=True)
    # The day the last reply was about, YYYY-MM-DD, or empty. The next message
    # is about that day unless it names another one.
    talk_day = models.CharField(max_length=10, blank=True, default="", db_default="")
    # What the last reply asked for when the LLM leads the conversation:
    # "accommodation", "home", "time", "day", "pick" or empty.
    asked_topic = models.CharField(max_length=20, blank=True, default="", db_default="")
    # A place picked from a list without a day, waiting for the day:
    # {"place", "start", "end"}; otherwise null.
    awaiting_pick = models.JSONField(null=True, blank=True)
    # What the user does not want to be asked about again: {"accommodation": "declined", …}.
    topic_notes = models.JSONField(default=dict, db_default={}, blank=True)
    # Where a day of the stay starts and ends, as far as the user said so:
    # {"2026-12-14": {"start": "stay", "end": "open"}}. Without an entry nothing
    # is assumed, see planning.itinerary.Itinerary.at_stay.
    day_ends = models.JSONField(default=dict, db_default={}, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.title


class Place(models.Model):
    """An exact place of the trip: where the user starts and where they stay.

    Airports are not stored here; they are the ends of the flight legs.
    """

    class Role(models.TextChoices):
        HOME = "home"
        ACCOMMODATION = "accommodation"

    session = models.ForeignKey(PlanningSession, on_delete=models.CASCADE, related_name="places")
    role = models.CharField(max_length=20, choices=Role.choices)
    # What the user wrote, and what the address search made of it.
    address = models.CharField(max_length=200)
    label = models.CharField(max_length=300)
    latitude = models.FloatField()
    longitude = models.FloatField()
    data_source = models.CharField(max_length=30, blank=True)
    # An accommodation picked from a list: what the Places Service knows about
    # it (name, kind, stars, web site, phone). Empty for a typed address.
    info = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["session", "role"], name="one_place_per_role"),
        ]

    def __str__(self) -> str:
        return f"{self.role}: {self.label}"


class Route(models.Model):
    """One way of the trip: to the airport, the flight, on to the accommodation,
    and the same back.

    A route consists of legs. The ways to and from the airport depend on their
    flight; when the flight changes they are marked stale and planned again.
    """

    class Kind(models.TextChoices):
        ACCESS = "access"  # home -> departure airport
        MAIN = "main"  # the chosen connection
        EGRESS = "egress"  # arrival airport -> accommodation
        RETURN_ACCESS = "return_access"  # accommodation -> airport, for the flight back
        RETURN = "return"  # the flight back of a round trip
        RETURN_EGRESS = "return_egress"  # home airport -> home

    class State(models.TextChoices):
        CHOSEN = "chosen"
        STALE = "stale"

    session = models.ForeignKey(PlanningSession, on_delete=models.CASCADE, related_name="routes")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    state = models.CharField(max_length=10, choices=State.choices, default=State.CHOSEN)
    depends_on = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE, related_name="dependents"
    )
    # "flight", "transit", "taxi" or "car".
    mode = models.CharField(max_length=10)
    # ID of the connection in the search result (flights only).
    journey_id = models.CharField(max_length=200, blank=True)
    # True if the times are computed from the distance, not from a timetable.
    is_estimate = models.BooleanField(default=False)
    # Who delivered the route: "flight-service", "dummy", "transitous", "estimate" …
    data_source = models.CharField(max_length=30, blank=True)
    price_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    price_currency = models.CharField(max_length=3, blank=True)
    price_basis = models.CharField(max_length=12, blank=True)
    # "service": a price from the data source; "estimate": cached or computed.
    price_source = models.CharField(max_length=10, blank=True)
    booking_url = models.URLField(max_length=1000, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["session", "kind"], name="one_route_per_kind"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} ({self.mode})"


class Leg(models.Model):
    """One section of a route without a change: a flight, a train ride, a walk."""

    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name="legs")
    position = models.PositiveSmallIntegerField()
    # "flight", "walk", "transit", "taxi" or "car".
    mode = models.CharField(max_length=10)
    # For public transport: "subway", "bus", "regional_rail" …
    vehicle = models.CharField(max_length=30, blank=True)
    origin_name = models.CharField(max_length=300)
    origin_code = models.CharField(max_length=10, blank=True)
    origin_latitude = models.FloatField()
    origin_longitude = models.FloatField()
    destination_name = models.CharField(max_length=300)
    destination_code = models.CharField(max_length=10, blank=True)
    destination_latitude = models.FloatField()
    destination_longitude = models.FloatField()
    # Stored in UTC; the offset (minutes) is the local time at that place.
    departure_at = models.DateTimeField()
    departure_offset = models.SmallIntegerField(default=0)
    arrival_at = models.DateTimeField()
    arrival_offset = models.SmallIntegerField(default=0)
    operator = models.CharField(max_length=100, blank=True)
    # Flight number or line.
    number = models.CharField(max_length=30, blank=True)
    distance_km = models.FloatField(null=True, blank=True)
    # Points [[latitude, longitude], …] of the line on the map; empty for flights.
    geometry = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["route", "position"], name="leg_position_once"),
        ]

    def __str__(self) -> str:
        return f"{self.mode}: {self.origin_name} -> {self.destination_name}"


class PublicRequestWindow(models.Model):
    key = models.CharField(max_length=80, primary_key=True)
    expires_at = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField()


class Message(models.Model):
    """One chat message of a planning session, from the user or the Main-Agent."""

    class Role(models.TextChoices):
        USER = "user"
        ASSISTANT = "assistant"

    # The primary key keeps the order of the conversation; `public_id` is the
    # ID the API shows.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    session = models.ForeignKey(
        PlanningSession, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField()
    # Search result attached to an answer of the agent, otherwise null.
    result = models.JSONField(null=True, blank=True)
    # A list of sights or restaurants the agent offered with this answer:
    # {"kind", "date", "time", "near", "places"}; otherwise null.
    suggestions = models.JSONField(null=True, blank=True)
    # Ways the user can choose from with this answer, as clickable options:
    # [{"kind", "title", "advice", "options": [{"key", "mode", "label", "chosen"}]}]; otherwise null.
    choices = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.role}: {self.content[:50]}"


class DayItem(models.Model):
    """An entry in a day of the stay: an appointment of the user, a sight, a restaurant."""

    class Kind(models.TextChoices):
        APPOINTMENT = "appointment"
        SIGHT = "sight"
        RESTAURANT = "restaurant"

    session = models.ForeignKey(PlanningSession, on_delete=models.CASCADE, related_name="day_items")
    date = models.DateField()
    # Local time at the destination; both empty if the user gave no time.
    start = models.TimeField(null=True, blank=True)
    end = models.TimeField(null=True, blank=True)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    title = models.CharField(max_length=200)
    # The place as the Places Service delivered it (name, coordinates,
    # description, picture, opening hours …); for an appointment the place the
    # user named, or empty.
    place = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["date", "start", "id"]

    def __str__(self) -> str:
        return f"{self.date} {self.title}"
