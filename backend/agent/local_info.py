"""Local facts the agent shows next to a plan: how to get a taxi.

These are looked up by hand, not asked from the LLM: a phone number that is
slightly wrong is worse than none. A city without an entry gets the general
hint only. Nothing can be booked through Traveller; this is information.

Checked on 2026-11-30: taxi-berlin.de.
"""

# City (as in the trip state) -> local taxi services.
TAXI = {
    "Berlin": [
        {"name": "Taxi Berlin", "phone": "030 20 20 20", "url": "https://www.taxi-berlin.de"},
    ],
}

# Apps for booking a ride in many European cities. Whether one of them works
# in a given city is not checked, and the texts say so.
RIDE_APPS = [
    {"name": "Uber", "phone": None, "url": "https://www.uber.com"},
    {"name": "Bolt", "phone": None, "url": "https://bolt.eu"},
    {"name": "FREENOW", "phone": None, "url": "https://www.free-now.com"},
]


def taxi_contacts(city: str | None) -> list[dict]:
    """For the API: local services first (`kind: local`), then the apps (`kind: app`)."""
    local = [{**entry, "kind": "local"} for entry in TAXI.get(city or "", [])]
    return [*local, *({**entry, "kind": "app"} for entry in RIDE_APPS)]


def taxi_hint(city: str | None) -> str:
    """One German sentence for the chat."""
    apps = ", ".join(entry["name"] for entry in RIDE_APPS[:-1]) + f" oder {RIDE_APPS[-1]['name']}"
    local = TAXI.get(city or "", [])
    if not local:
        return (
            "Bestell das Taxi rechtzeitig vor, zum Beispiel bei einer Taxizentrale vor Ort oder "
            f"über eine App wie {apps} (nicht in jeder Stadt verfügbar)."
        )
    services = "; ".join(
        f"{entry['name']}, Tel. {entry['phone']} ({entry['url'].removeprefix('https://www.')})"
        for entry in local
    )
    return (
        f"Bestell das Taxi rechtzeitig vor. In {city}: {services}. "
        f"Je nach Stadt gehen auch Apps wie {apps}."
    )
