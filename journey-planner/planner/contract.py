"""Search request of the Main-Agent, see docs/SEARCH_CONTRACT.md (AG04 #33)."""

import datetime

from rest_framework import serializers

SUPPORTED_MODES = ("flight",)
PRICE_BASES = ("per_person", "trip_total")


class DepartureSerializer(serializers.Serializer):
    earliest = serializers.DateField()
    latest = serializers.DateField()

    def validate(self, attrs):
        if attrs["latest"] < attrs["earliest"]:
            raise serializers.ValidationError(
                {"latest": ["Must not be before the earliest departure date."]}
            )
        return attrs


class MoneySerializer(serializers.Serializer):
    amount = serializers.FloatField(min_value=0.01)
    currency = serializers.RegexField(r"^[A-Za-z]{3}$")
    basis = serializers.ChoiceField(choices=PRICE_BASES)

    def validate_currency(self, value):
        return value.upper()


class SearchRequestSerializer(serializers.Serializer):
    origin = serializers.CharField(max_length=100)
    destination = serializers.CharField(max_length=100)
    departure = DepartureSerializer()
    travelers = serializers.IntegerField(min_value=1)
    max_price = MoneySerializer(allow_null=True)
    max_stops = serializers.IntegerField(min_value=0, allow_null=True)
    modes = serializers.ListField(
        child=serializers.ChoiceField(choices=SUPPORTED_MODES), allow_empty=False
    )

    def get_fields(self):
        fields = super().get_fields()
        # "return" is a Python keyword and cannot be declared as an attribute.
        # A window makes the search a round trip; null means one-way.
        fields["return"] = DepartureSerializer(allow_null=True)
        return fields

    def validate(self, attrs):
        back = attrs.get("return")
        if back and back["latest"] < attrs["departure"]["earliest"]:
            raise serializers.ValidationError(
                {"return": ["Must not be before the departure."]}
            )
        return attrs


class GeocodeRequestSerializer(serializers.Serializer):
    """POST /geocode: an address as the user wrote it."""

    query = serializers.CharField(max_length=200)
    #: City the address is expected in, e.g. the origin of the trip.
    near = serializers.CharField(max_length=100, required=False, allow_null=True, allow_blank=True)


class PointSerializer(serializers.Serializer):
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(max_length=200, required=False, allow_null=True, allow_blank=True)
    #: IATA code if the point is an airport; the way then ends at its terminal.
    code = serializers.CharField(max_length=4, required=False, allow_null=True, allow_blank=True)


class LocalRouteRequestSerializer(serializers.Serializer):
    """POST /local-route: a way between two points, tied to one time.

    `arrive_by`: be there at the latest then (way to the airport).
    `depart_after`: leave at the earliest then (way from the airport).
    """

    origin = PointSerializer()
    destination = PointSerializer()
    arrive_by = serializers.DateTimeField(required=False, allow_null=True)
    depart_after = serializers.DateTimeField(required=False, allow_null=True)
    #: "walk" and "auto" (walk or public transport, whichever suits) are for the
    #: short ways of a day at the destination.
    mode = serializers.ChoiceField(choices=("transit", "taxi", "car", "walk", "auto"), default="transit")

    def validate(self, attrs):
        if bool(attrs.get("arrive_by")) == bool(attrs.get("depart_after")):
            raise serializers.ValidationError(
                {"arrive_by": ["Give exactly one of arrive_by and depart_after."]}
            )
        for name in ("arrive_by", "depart_after"):
            moment = attrs.get(name)
            if moment is not None and moment.tzinfo is None:
                raise serializers.ValidationError({name: ["Needs a UTC offset."]})
        return attrs


class PlaceSearchRequestSerializer(serializers.Serializer):
    """POST /place-search: sights, restaurants or accommodation around a point."""

    kind = serializers.ChoiceField(choices=("sights", "restaurants", "accommodation"))
    center = PointSerializer()
    limit = serializers.IntegerField(min_value=1, max_value=20, default=6)
    radius_km = serializers.FloatField(min_value=0.1, max_value=20, required=False, allow_null=True)
    #: Restaurants only, e.g. "italian".
    cuisine = serializers.CharField(max_length=40, required=False, allow_null=True, allow_blank=True)
    #: Accommodation only: one kind of it; null for all kinds.
    category = serializers.ChoiceField(
        choices=("hotel", "hostel", "guest_house", "apartment"), required=False, allow_null=True
    )
    language = serializers.ChoiceField(choices=("de", "en"), default="de")


# -- the components, each on its own (planner/component_views.py) ------------------


class TimedRouteRequestSerializer(serializers.Serializer):
    """A way between two points, tied to exactly one time (transit and taxi components)."""

    origin = PointSerializer()
    destination = PointSerializer()
    arrive_by = serializers.DateTimeField(required=False, allow_null=True)
    depart_after = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs):
        return LocalRouteRequestSerializer.validate(self, attrs)


class ComponentPlaceRequestSerializer(PlaceSearchRequestSerializer):
    """The full interface of the Places Service: also paging, exclusions and stars."""

    offset = serializers.IntegerField(min_value=0, max_value=200, default=0)
    exclude_ids = serializers.ListField(
        child=serializers.CharField(max_length=60), required=False, default=list, max_length=100
    )
    min_stars = serializers.FloatField(min_value=1, max_value=5, required=False, allow_null=True)


class FlightComponentRequestSerializer(serializers.Serializer):
    """Single flights of one direction, before the route calculator combines and ranks them."""

    origin = serializers.CharField(max_length=100)
    destination = serializers.CharField(max_length=100)
    departure = DepartureSerializer()
    travelers = serializers.IntegerField(min_value=1, max_value=9, default=1)


class StayPriceSerializer(serializers.Serializer):
    """What the place to stay costs, if the traveller or a source knows it."""

    amount = serializers.FloatField(min_value=0)
    currency = serializers.RegexField(r"^[A-Za-z]{3}$")
    basis = serializers.ChoiceField(choices=("per_night", "per_person_per_night", "trip_total"), default="per_night")


class BudgetSerializer(serializers.Serializer):
    amount = serializers.FloatField(min_value=0.01)
    currency = serializers.RegexField(r"^[A-Za-z]{3}$")
    basis = serializers.ChoiceField(choices=("trip_total", "per_person"), default="trip_total")


class TripRequestSerializer(serializers.Serializer):
    """POST /trip: one flight option of /plan, made a trip from door to door (planner/trip.py)."""

    WAYS = ("access", "egress", "return_access", "return_egress")

    journey = serializers.DictField()
    travelers = serializers.IntegerField(min_value=1, max_value=9, default=1)
    home = PointSerializer(required=False, allow_null=True)
    stay = PointSerializer(required=False, allow_null=True)
    stay_price = StayPriceSerializer(required=False, allow_null=True)
    budget = BudgetSerializer(required=False, allow_null=True)
    #: The mode per way; "auto" (default) is the way the planner would plan.
    ways = serializers.DictField(child=serializers.ChoiceField(choices=("auto", "transit", "taxi", "walk")),
                                 required=False)

    def validate_journey(self, value):
        for flight in (value, value.get("inbound")):
            if flight is None:
                continue
            legs = flight.get("legs") if isinstance(flight, dict) else None
            if not isinstance(legs, list) or not legs:
                raise serializers.ValidationError("A flight needs its legs, as /plan answers them.")
            for leg in legs:
                try:
                    datetime.datetime.fromisoformat(leg["departure"])
                    datetime.datetime.fromisoformat(leg["arrival"])
                except (KeyError, TypeError, ValueError):
                    raise serializers.ValidationError("Every leg needs departure and arrival as ISO 8601.") from None
        return value

    def validate_ways(self, value):
        unknown = set(value) - set(self.WAYS)
        if unknown:
            raise serializers.ValidationError(f"Unknown ways: {', '.join(sorted(unknown))}.")
        return value
