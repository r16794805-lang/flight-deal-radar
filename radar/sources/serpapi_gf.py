"""Google Flights über SerpApi (Live-Preise, Free-Plan 250 Abfragen/Monat).

Doku: https://serpapi.com/google-flights-api
Eine Abfrage deckt mehrere Abflug- und Zielflughäfen für EIN Datumspaar ab.
"""
from __future__ import annotations

import requests

from .base import Offer, SourceReport

API = "https://serpapi.com/search.json"


class SerpApiGoogleFlights:
    name = "serpapi"
    label = "Google Flights (über SerpApi)"

    def __init__(self, key: str | None, session: requests.Session | None = None):
        self.key = key
        self.http = session or requests.Session()
        self.report = SourceReport(self.name, self.label)
        if not key:
            self.report.status = "skipped"
            self.report.message = "Kein SERPAPI_KEY hinterlegt – Google Flights nicht abgefragt."

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def search(self, origins: list[str], dests: list[str], out_date: str, ret_date: str, s: dict) -> list[Offer]:
        bags = 1 if s.get("baggage") == "cabin" else 0
        params = {
            "engine": "google_flights", "api_key": self.key,
            "departure_id": ",".join(origins), "arrival_id": ",".join(dests),
            "outbound_date": out_date, "return_date": ret_date, "type": "1",
            # adults=1: Preis pro Person; Gesamtpreis = x Personen (auf der Karte so gekennzeichnet)
            "adults": "1", "currency": "EUR", "hl": "de", "gl": "de",
            "stops": {0: "1", 1: "2", 2: "3"}.get(int(s.get("max_stops", 2)), "0"),
            "bags": str(bags),
        }
        self.report.requests += 1
        try:
            r = self.http.get(API, params=params, timeout=90)
            js = r.json()
        except (requests.RequestException, ValueError) as e:
            self.report.fail(f"{out_date}/{ret_date}: {e}")
            return []
        if r.status_code != 200 or js.get("error"):
            msg = js.get("error") or f"HTTP {r.status_code}"
            # "no results" ist kein technischer Fehler
            if "hasn't returned any results" in str(msg):
                return []
            self.report.fail(f"{out_date}/{ret_date}: {msg}")
            return []
        gf_url = (js.get("search_metadata") or {}).get("google_flights_url", "")
        pi = js.get("price_insights") or {}
        insights = None
        if pi:
            insights = {"lowest": pi.get("lowest_price"), "level": pi.get("price_level"),
                        "typical": pi.get("typical_price_range")}
        offers = []
        for it in (js.get("best_flights") or []) + (js.get("other_flights") or []):
            o = self._itinerary(it, out_date, ret_date, gf_url, insights, bags)
            if o:
                offers.append(o)
        return offers

    def _itinerary(self, it: dict, out_date, ret_date, gf_url, insights, bags) -> Offer | None:
        segs = it.get("flights") or []
        price = it.get("price")
        if not segs or not price:
            return None
        first, last = segs[0], segs[-1]
        o_code = (first.get("departure_airport") or {}).get("id")
        d_code = (last.get("arrival_airport") or {}).get("id")
        airlines = []
        for sg in segs:
            if sg.get("airline") and sg["airline"] not in airlines:
                airlines.append(sg["airline"])
        legs = [{
            "from": (sg.get("departure_airport") or {}).get("id"),
            "to": (sg.get("arrival_airport") or {}).get("id"),
            "depart": (sg.get("departure_airport") or {}).get("time"),
            "arrive": (sg.get("arrival_airport") or {}).get("time"),
            "flight": sg.get("flight_number"), "airline": sg.get("airline"),
        } for sg in segs]
        lay = it.get("layovers") or []
        notes = ["Live-Preis von Google Flights (Hinflug-Details; Rückflug-Details auf Google Flights)."]
        if any(l.get("overnight") for l in lay):
            notes.append("Umstieg über Nacht.")
        if any((l.get("duration") or 999) < 75 for l in lay):
            notes.append("Knapper Umstieg (< 75 Min.).")
        return Offer(
            source=self.name, kind="roundtrip", origin=o_code, destination=d_code,
            return_from=d_code, return_to=o_code, depart_date=out_date, return_date=ret_date,
            price_pp=float(price), airlines=airlines, stops_out=len(lay), stops_back=None,
            duration_out_min=it.get("total_duration"),
            baggage=("inkl. 1 Handgepäckstück (Google-Gepäckfilter)" if bags
                     else "Preis gilt für persönlichen Gegenstand; Trolley ggf. Aufpreis"),
            provider="Google Flights", booking_url=gf_url, legs=legs, notes=notes,
            insights=insights,
        )
