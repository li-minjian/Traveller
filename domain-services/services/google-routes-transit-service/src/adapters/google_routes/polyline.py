"""Encoded polylines (the format of Google Maps) -> points [latitude, longitude] for the contract."""

from __future__ import annotations

MAX_POINTS = 500  # recommendation of the contract (README "Streckenverlauf"), not a hard limit
DECIMALS = 6  # about 10 cm


def decode(text: str, precision: int = 5) -> list[tuple[float, float]]:
    """Decodes an encoded polyline. Raises ValueError if the text is cut off."""
    factor = 10**precision
    points: list[tuple[float, float]] = []
    index = lat = lng = 0
    while index < len(text):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                if index >= len(text):
                    raise ValueError("polyline ends in the middle of a value")
                byte = ord(text[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lng += deltas[1]
        points.append((lat / factor, lng / factor))
    return points


def thin(points: list[tuple[float, float]], max_points: int = MAX_POINTS) -> list[tuple[float, float]]:
    """At most ``max_points`` points, evenly spread; the first and last point stay."""
    if len(points) <= max_points:
        return points
    last = len(points) - 1
    return [points[round(i * last / (max_points - 1))] for i in range(max_points)]


def to_geometry(points: list[tuple[float, float]]) -> list[list[float]]:
    """Contract format: [[latitude, longitude], ...], rounded, without repeated points."""
    geometry: list[list[float]] = []
    for lat, lng in thin(points):
        point = [round(lat, DECIMALS), round(lng, DECIMALS)]
        if not geometry or geometry[-1] != point:
            geometry.append(point)
    return geometry
