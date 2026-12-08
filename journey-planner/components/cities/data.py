"""The known cities: name, time zone, aliases, country and centre.

The sample flights, the address search and the list of places in the form
all work with these 30 European cities. Moved here from
planner/providers/dummy_flights.py, unchanged.
"""

# key -> (display name, time zone, further names the search accepts)
PLACES = {
    "berlin": ("Berlin", "Europe/Berlin", ("ber",)),
    "hamburg": ("Hamburg", "Europe/Berlin", ("ham",)),
    "muenchen": ("München", "Europe/Berlin", ("munich", "munchen", "muc")),
    "frankfurt": ("Frankfurt", "Europe/Berlin", ("frankfurt am main", "fra")),
    "koeln": ("Köln", "Europe/Berlin", ("cologne", "koln", "cgn")),
    "duesseldorf": ("Düsseldorf", "Europe/Berlin", ("dusseldorf", "dus")),
    "stuttgart": ("Stuttgart", "Europe/Berlin", ("str",)),
    "wien": ("Wien", "Europe/Vienna", ("vienna", "vie")),
    "zuerich": ("Zürich", "Europe/Zurich", ("zurich", "zrh")),
    "amsterdam": ("Amsterdam", "Europe/Amsterdam", ("ams",)),
    "paris": ("Paris", "Europe/Paris", ("cdg",)),
    "london": ("London", "Europe/London", ("lon", "lhr")),
    "dublin": ("Dublin", "Europe/Dublin", ("dub",)),
    "madrid": ("Madrid", "Europe/Madrid", ("mad",)),
    "barcelona": ("Barcelona", "Europe/Madrid", ("bcn",)),
    "palma": ("Palma de Mallorca", "Europe/Madrid", ("palma", "mallorca", "pmi")),
    "malaga": ("Málaga", "Europe/Madrid", ("malaga", "agp")),
    "lissabon": ("Lissabon", "Europe/Lisbon", ("lisbon", "lisboa", "lis")),
    "porto": ("Porto", "Europe/Lisbon", ("opo",)),
    "rom": ("Rom", "Europe/Rome", ("rome", "roma", "fco")),
    "mailand": ("Mailand", "Europe/Rome", ("milan", "milano", "mxp")),
    "nizza": ("Nizza", "Europe/Paris", ("nice", "nce")),
    "athen": ("Athen", "Europe/Athens", ("athens", "ath")),
    "istanbul": ("Istanbul", "Europe/Istanbul", ("ist",)),
    "kopenhagen": ("Kopenhagen", "Europe/Copenhagen", ("copenhagen", "cph")),
    "stockholm": ("Stockholm", "Europe/Stockholm", ("arn",)),
    "oslo": ("Oslo", "Europe/Oslo", ("osl",)),
    "prag": ("Prag", "Europe/Prague", ("prague", "praha", "prg")),
    "budapest": ("Budapest", "Europe/Budapest", ("bud",)),
    "warschau": ("Warschau", "Europe/Warsaw", ("warsaw", "warszawa", "waw")),
}

COUNTRIES = {
    "berlin": "Deutschland", "hamburg": "Deutschland", "muenchen": "Deutschland",
    "frankfurt": "Deutschland", "koeln": "Deutschland", "duesseldorf": "Deutschland",
    "stuttgart": "Deutschland", "wien": "Österreich", "zuerich": "Schweiz",
    "amsterdam": "Niederlande", "paris": "Frankreich", "nizza": "Frankreich",
    "london": "Vereinigtes Königreich", "dublin": "Irland", "madrid": "Spanien",
    "barcelona": "Spanien", "palma": "Spanien", "malaga": "Spanien", "lissabon": "Portugal",
    "porto": "Portugal", "rom": "Italien", "mailand": "Italien", "athen": "Griechenland",
    "istanbul": "Türkei", "kopenhagen": "Dänemark", "stockholm": "Schweden",
    "oslo": "Norwegen", "prag": "Tschechien", "budapest": "Ungarn", "warschau": "Polen",
}

# Latitude and longitude, used for the flight time of generated routes.
COORDINATES = {
    "berlin": (52.52, 13.40), "hamburg": (53.55, 9.99), "muenchen": (48.14, 11.58),
    "frankfurt": (50.11, 8.68), "koeln": (50.94, 6.96), "duesseldorf": (51.23, 6.77),
    "stuttgart": (48.78, 9.18), "wien": (48.21, 16.37), "zuerich": (47.37, 8.54),
    "amsterdam": (52.37, 4.90), "paris": (48.86, 2.35), "london": (51.51, -0.13),
    "dublin": (53.35, -6.26), "madrid": (40.42, -3.70), "barcelona": (41.39, 2.17),
    "palma": (39.57, 2.65), "malaga": (36.72, -4.42), "lissabon": (38.72, -9.14),
    "porto": (41.15, -8.61), "rom": (41.90, 12.50), "mailand": (45.46, 9.19),
    "nizza": (43.70, 7.27), "athen": (37.98, 23.73), "istanbul": (41.01, 28.98),
    "kopenhagen": (55.68, 12.57), "stockholm": (59.33, 18.07), "oslo": (59.91, 10.75),
    "prag": (50.08, 14.44), "budapest": (47.50, 19.04), "warschau": (52.23, 21.01),
}
