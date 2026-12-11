"""Voreinstellungen und Stammdaten (Flughäfen, Ziele, Umsteige-Hubs)."""
from __future__ import annotations

import copy
import math

# Abflughäfen in Mitteleuropa mit Koordinaten (für den Nearby Airport Finder).
AIRPORTS = {
    "MUC": ("München", 48.354, 11.786),
    "NUE": ("Nürnberg", 49.499, 11.078),
    "SZG": ("Salzburg", 47.793, 13.004),
    "LNZ": ("Linz", 48.234, 14.188),
    "VIE": ("Wien", 48.110, 16.570),
    "PRG": ("Prag", 50.101, 14.260),
    "INN": ("Innsbruck", 47.260, 11.344),
    "FMM": ("Memmingen", 47.989, 10.239),
    "STR": ("Stuttgart", 48.690, 9.222),
    "BTS": ("Bratislava", 48.170, 17.213),
    "GRZ": ("Graz", 46.991, 15.440),
    "BRQ": ("Brünn", 49.151, 16.694),
    "LEJ": ("Leipzig", 51.432, 12.242),
    "DRS": ("Dresden", 51.134, 13.767),
    "FRA": ("Frankfurt", 50.033, 8.570),
    "BUD": ("Budapest", 47.439, 19.262),
    "ZRH": ("Zürich", 47.464, 8.549),
    "BER": ("Berlin", 52.366, 13.503),
    "VCE": ("Venedig", 45.505, 12.352),
    "LJU": ("Ljubljana", 46.224, 14.458),
    "ZAG": ("Zagreb", 45.743, 16.069),
    "MXP": ("Mailand", 45.630, 8.723),
    "KRK": ("Krakau", 50.078, 19.785),
    "WAW": ("Warschau", 52.166, 20.967),
    "DUS": ("Düsseldorf", 51.289, 6.767),
    "AMS": ("Amsterdam", 52.310, 4.768),
}

# Ziele in Südostasien.
DESTINATIONS = {
    "MNL": ("Manila", "Philippinen"),
    "CEB": ("Cebu", "Philippinen"),
    "BKK": ("Bangkok", "Thailand"),
    "HKT": ("Phuket", "Thailand"),
    "CNX": ("Chiang Mai", "Thailand"),
    "SGN": ("Ho-Chi-Minh-Stadt", "Vietnam"),
    "HAN": ("Hanoi", "Vietnam"),
    "DAD": ("Da Nang", "Vietnam"),
    "DPS": ("Bali (Denpasar)", "Indonesien"),
    "CGK": ("Jakarta", "Indonesien"),
    "KUL": ("Kuala Lumpur", "Malaysia"),
    "SIN": ("Singapur", "Singapur"),
    "PNH": ("Phnom Penh", "Kambodscha"),
}

# Drehkreuze für getrennte Tickets (Separate Ticket Finder).
HUBS = {
    "IST": "Istanbul",
    "DXB": "Dubai",
    "SHJ": "Sharjah",
    "AUH": "Abu Dhabi",
    "DOH": "Doha",
    "ATH": "Athen",
    "LON": "London",
}

DEFAULT_SETTINGS = {
    "home": {"name": "Hohenau (94545)", "lat": 48.85, "lon": 13.49},
    "period_from": "2027-09-01",
    "period_to": "2027-09-30",
    "stay_min": 10,
    "stay_max": 18,
    "adults": 2,
    "max_distance_km": 400,
    # Weiter entfernte Flughäfen werden nur gezeigt, wenn sie p.P. so viel sparen:
    "extended_distance_km": 800,
    "extended_min_saving_eur": 80,
    "destinations": ["MNL", "CEB", "BKK", "HKT", "SGN", "HAN", "DAD", "DPS", "KUL", "SIN", "CGK"],
    "max_budget_pp": 0,          # 0 = kein Limit
    "baggage": "personal",       # personal = nur kleines Handgepäck, cabin = Trolley
    "max_stops": 2,
    "frequency_hours": 24,
    "open_jaw": True,
    "separate_tickets": True,
    "min_connection_minutes": 180,
    "alert_score": 85,
    "alert_price_pp": 0,         # 0 = aus
    "serpapi_monthly_budget": 240,
    "serpapi_per_run": 7,
}


def merged_settings(user: dict | None) -> dict:
    s = copy.deepcopy(DEFAULT_SETTINGS)
    for k, v in (user or {}).items():
        if k in s and v is not None:
            s[k] = v
    s["stay_min"] = max(1, int(s["stay_min"]))
    s["stay_max"] = max(s["stay_min"], int(s["stay_max"]))
    s["adults"] = max(1, int(s["adults"]))
    s["destinations"] = [d for d in s["destinations"] if d in DESTINATIONS] or DEFAULT_SETTINGS["destinations"]
    return s


def distance_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearby_airports(settings: dict) -> list[dict]:
    """Alle Flughäfen mit Entfernung; ring = 'near' (im Radius) oder 'extended'."""
    h = settings["home"]
    out = []
    for code, (name, lat, lon) in AIRPORTS.items():
        # Luftlinie * 1.25 als grobe Straßenentfernung
        d = round(distance_km(h["lat"], h["lon"], lat, lon) * 1.25)
        if d <= settings["max_distance_km"]:
            ring = "near"
        elif d <= settings["extended_distance_km"]:
            ring = "extended"
        else:
            continue
        out.append({"code": code, "name": name, "road_km": d, "ring": ring})
    return sorted(out, key=lambda a: a["road_km"])
