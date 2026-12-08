"""Encoded polylines, the line format of Transitous and Google Maps.

The Google Routes Transit Service (domain-services/services/
google-routes-transit-service/src/adapters/google_routes/polyline.py) decodes
the same format; the services share no code by design.
"""


def decode_polyline(text: str, precision: int = 5) -> list[tuple[float, float]]:
    """Decode an encoded polyline (the format of Google Maps, any precision)."""
    factor = 10 ** precision
    points, index, lat, lon = [], 0, 0, 0
    while index < len(text):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                byte = ord(text[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        points.append((lat / factor, lon / factor))
    return points
