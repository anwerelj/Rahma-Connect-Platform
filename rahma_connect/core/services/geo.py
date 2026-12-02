"""Calculs de distance (BF9) — formule de Haversine, sans PostGIS (§9.4)."""

from math import asin, cos, radians, sin, sqrt

RAYON_TERRE_KM = 6371.0


def haversine_km(lat1, lon1, lat2, lon2):
    """Distance en km entre deux points, ou None si une coordonnée manque."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    lat1, lon1, lat2, lon2 = map(lambda v: radians(float(v)), (lat1, lon1, lat2, lon2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return round(2 * RAYON_TERRE_KM * asin(sqrt(a)), 1)


def distance_entre(a, b):
    """Distance entre deux objets ayant des attributs latitude / longitude."""
    if a is None or b is None:
        return None
    return haversine_km(a.latitude, a.longitude, b.latitude, b.longitude)
