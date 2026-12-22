import math

EARTH_RADIUS_KM = 6371.0
DELIVERY_SPEED_KMH = 25.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometres between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def travel_minutes(distance_km: float) -> float:
    return (distance_km / DELIVERY_SPEED_KMH) * 60.0


def calculate_eta_minutes(max_prep_minutes: int, distance_km: float) -> int:
    """ETA = ceil(max item prep time + haversine travel time at 25 km/h)."""
    return math.ceil(max_prep_minutes + travel_minutes(distance_km))
