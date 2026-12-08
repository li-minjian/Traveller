"""Main airport of each place in PLACES: name, IATA code and coordinates.

The sample flights use this table so that their legs carry the same stop
information as the flights of the real Flight Service (name, code,
coordinates). Coordinates are rounded to four decimals.

Moved here from planner/providers/hubs.py, unchanged.
"""

# key (as in components.cities.data.PLACES) -> (airport name, IATA code, latitude, longitude)
AIRPORTS = {
    "berlin": ("Flughafen Berlin Brandenburg", "BER", 52.3667, 13.5033),
    "hamburg": ("Flughafen Hamburg", "HAM", 53.6304, 9.9882),
    "muenchen": ("Flughafen München", "MUC", 48.3538, 11.7861),
    "frankfurt": ("Flughafen Frankfurt am Main", "FRA", 50.0379, 8.5622),
    "koeln": ("Flughafen Köln/Bonn", "CGN", 50.8659, 7.1427),
    "duesseldorf": ("Flughafen Düsseldorf", "DUS", 51.2895, 6.7668),
    "stuttgart": ("Flughafen Stuttgart", "STR", 48.6899, 9.2220),
    "wien": ("Flughafen Wien-Schwechat", "VIE", 48.1103, 16.5697),
    "zuerich": ("Flughafen Zürich", "ZRH", 47.4582, 8.5555),
    "amsterdam": ("Amsterdam Airport Schiphol", "AMS", 52.3105, 4.7683),
    "paris": ("Paris Charles de Gaulle", "CDG", 49.0097, 2.5479),
    "nizza": ("Aéroport Nice Côte d'Azur", "NCE", 43.6584, 7.2159),
    "london": ("London Heathrow", "LHR", 51.4700, -0.4543),
    "dublin": ("Dublin Airport", "DUB", 53.4264, -6.2499),
    "madrid": ("Madrid-Barajas", "MAD", 40.4983, -3.5676),
    "barcelona": ("Barcelona-El Prat", "BCN", 41.2974, 2.0833),
    "palma": ("Palma de Mallorca", "PMI", 39.5517, 2.7388),
    "malaga": ("Málaga-Costa del Sol", "AGP", 36.6749, -4.4991),
    "lissabon": ("Aeroporto de Lisboa", "LIS", 38.7742, -9.1342),
    "porto": ("Aeroporto do Porto", "OPO", 41.2481, -8.6814),
    "rom": ("Roma Fiumicino", "FCO", 41.8003, 12.2389),
    "mailand": ("Milano Malpensa", "MXP", 45.6306, 8.7281),
    "athen": ("Athens International Airport", "ATH", 37.9364, 23.9445),
    "istanbul": ("Istanbul Airport", "IST", 41.2753, 28.7519),
    "kopenhagen": ("Københavns Lufthavn", "CPH", 55.6180, 12.6508),
    "stockholm": ("Stockholm Arlanda", "ARN", 59.6498, 17.9238),
    "oslo": ("Oslo Lufthavn Gardermoen", "OSL", 60.1976, 11.1004),
    "prag": ("Letiště Václava Havla Praha", "PRG", 50.1008, 14.2600),
    "budapest": ("Budapest Liszt Ferenc", "BUD", 47.4369, 19.2556),
    "warschau": ("Lotnisko Chopina w Warszawie", "WAW", 52.1657, 20.9671),
}


# IATA code -> where passengers arrive by train or bus: the station at the
# terminal. An airport's own coordinates are the middle of the airfield, a
# long walk from any stop. Only airports that were looked up; all others are
# routed to their own coordinates.
TERMINALS = {
    "BER": (52.3647, 13.5096),
    "MUC": (48.3538, 11.7861),
    "FRA": (50.0513, 8.5718),
    "LIS": (38.7690, -9.1284),
}


def airport_stop(key: str) -> dict:
    """The stop of a leg in the shape of the Domain Service contract."""
    name, code, latitude, longitude = AIRPORTS[key]
    return {"name": name, "code": code, "coordinates": {"latitude": latitude, "longitude": longitude}}
