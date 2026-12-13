"""Invented places, for tests and for a stack without network (PLACES_SOURCE=sample).

Every request gets the same places at fixed offsets from its centre, so a
test can rely on names, order and distances. They are marked with the source
"sample" and never mixed with real places.
"""

from __future__ import annotations

from .request import SearchRequest
from .search import distance_m, result, window

# (name, category, offset north in degrees, offset east in degrees, extras)
_SIGHTS = (
    ("Beispiel-Burg", "attraction", 0.004, 0.002, {"popularity": 31, "opening_hours": "Mo-Su 09:00-18:00", "fee": True, "charge": "15 EUR"}),
    ("Beispiel-Museum", "museum", -0.003, 0.004, {"popularity": 26, "opening_hours": "Tu-Su 10:00-18:00", "fee": True, "charge": "10 EUR"}),
    ("Beispiel-Aussichtspunkt", "viewpoint", 0.006, -0.003, {"popularity": 18, "fee": False}),
    ("Beispiel-Platz", "attraction", -0.001, -0.002, {"popularity": 12}),
    ("Beispiel-Galerie", "gallery", 0.002, 0.007, {"popularity": 7, "opening_hours": "We-Su 11:00-19:00"}),
    ("Beispiel-Denkmal", "monument", -0.006, -0.005, {"popularity": 4}),
)
_RESTAURANTS = (
    ("Beispiel-Fischrestaurant", "restaurant", 0.001, 0.001, {"cuisine": ["seafood", "portuguese"], "opening_hours": "Tu-Sa 12:00-22:30"}),
    ("Trattoria Beispiel", "restaurant", -0.002, 0.001, {"cuisine": ["italian", "pizza"], "opening_hours": "Mo-Su 12:00-23:00"}),
    ("Beispiel-Bistro", "restaurant", 0.002, -0.002, {"cuisine": ["regional"]}),
    ("Sushi Beispiel", "restaurant", -0.003, -0.003, {"cuisine": ["japanese", "sushi"], "opening_hours": "Mo-Sa 18:00-23:00"}),
    ("Beispiel-Grill", "restaurant", 0.004, 0.003, {"cuisine": ["steak house"]}),
    ("Café Beispiel", "restaurant", -0.004, 0.004, {"cuisine": []}),
)
_ACCOMMODATION = (
    ("Hotel Beispiel", "hotel", 0.001, -0.001, {"stars": 4.0, "phone": "+00 000 000 001"}),
    ("Beispiel-Hostel", "hostel", -0.001, 0.002, {}),
    ("Pension Beispiel", "guest_house", 0.003, 0.001, {"stars": 2.0}),
    ("Beispiel-Apartments", "apartment", -0.003, -0.002, {}),
    ("Grand Hotel Beispiel", "hotel", 0.005, 0.004, {"stars": 5.0}),
    ("Hotel am Beispielplatz", "hotel", -0.005, 0.005, {"stars": 3.0}),
)
_SAMPLES = {"sights": _SIGHTS, "restaurants": _RESTAURANTS, "accommodation": _ACCOMMODATION}
_KIND = {"sights": "sight", "restaurants": "restaurant", "accommodation": "accommodation"}


class SampleSearch:
    source_ids = ("sample",)

    async def search(self, request: SearchRequest) -> dict:
        sights = request.kind == "sights"
        places = []
        for index, (name, category, north, east, extras) in enumerate(_SAMPLES[request.kind], start=1):
            latitude, longitude = round(request.latitude + north, 6), round(request.longitude + east, 6)
            slug = name.lower().replace(" ", "-")
            places.append({
                "id": f"sample-{request.kind}-{index}",
                "kind": _KIND[request.kind],
                "name": name,
                "category": category,
                "coordinates": {"latitude": latitude, "longitude": longitude},
                "distance_m": distance_m(request.latitude, request.longitude, latitude, longitude),
                "address": f"Beispielstraße {index}",
                "description": f"{name} ist ein erfundener Ort für Tests." if sights else None,
                "image_url": None,
                "wikipedia_url": None,
                "website": f"https://example.org/{slug}",
                "phone": None,
                "opening_hours": None,
                "fee": None,
                "charge": None,
                "cuisine": [],
                "popularity": None,
                "stars": None,
                "sources": ["sample"],
                **extras,
            })
        if request.cuisine:
            wanted = request.cuisine.lower()
            places = [
                entry for entry in places
                if wanted in entry["name"].lower() or any(wanted in kind for kind in entry["cuisine"])
            ]
        if request.category:
            places = [entry for entry in places if entry["category"] == request.category]
        if sights:
            places.sort(key=lambda entry: (-(entry["popularity"] or 0), entry["distance_m"]))
        else:
            places.sort(key=lambda entry: entry["distance_m"])
        shown, total = window(request, places)
        answer = result(request, shown, [], total=total)
        answer["attribution"] = "Invented sample places."
        return answer
