"""Geocoding: an address or a place name -> coordinates.

    from components.geocoding import GeocodeQuery, PhotonGeocoder

    results = PhotonGeocoder("traveller/0.1").search(GeocodeQuery("Alexanderplatz 1", near="Berlin"))
    results[0].latitude, results[0].longitude, results[0].label

Two sources behind one interface (`Geocoder`):

* `PhotonGeocoder`: Photon (https://photon.komoot.io), a search on
  OpenStreetMap data. No key, no account.
* `DummyGeocoder`: no network. Every address gets a fixed point near the
  centre of the known city it names, so tests and the CI stack always get the
  same answer.

A source that cannot answer raises `GeocodingUnavailable`; "nothing found" is
an empty list. HTTP: POST /components/geocoding; the older POST /geocode of
the planner answers from the same component.
"""

from components.geocoding.sources import DummyGeocoder, PhotonGeocoder
from components.geocoding.types import GeocodeQuery, GeocodeResult, Geocoder, GeocodingUnavailable

__all__ = ["DummyGeocoder", "GeocodeQuery", "GeocodeResult", "Geocoder", "GeocodingUnavailable", "PhotonGeocoder"]
