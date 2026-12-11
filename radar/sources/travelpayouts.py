"""Travelpayouts / Aviasales Data API (kostenlos, Token nötig).

Liefert zwischengespeicherte Preise aus echten Aviasales-Suchen der letzten Tage.
Doku: https://support.travelpayouts.com/hc/en-us/articles/203956163
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta

import requests

from .base import Offer, SourceReport

API = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"


def months_between(d1: date, d2: date) -> list[str]:
    out, cur = [], date(d1.year, d1.month, 1)
    while cur <= d2:
        out.append(cur.strftime("%Y-%m"))
        cur = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
    return out


def parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def booking_url(link: str | None) -> str:
    if not link:
        return ""
    if link.startswith("http"):
        return link
    if not link.startswith("/"):
        link = "/" + link
    if not link.startswith("/search"):
        link = "/search" + link
    return "https://www.aviasales.de" + link


class Travelpayouts:
    name = "travelpayouts"
    label = "Aviasales (Travelpayouts Data API)"

    def __init__(self, token: str | None, session: requests.Session | None = None, pause: float = 0.12):
        self.token = token
        self.http = session or requests.Session()
        self.pause = pause
        self.report = SourceReport(self.name, self.label)
        self.auth_failed = False
        if not token:
            self.report.status = "skipped"
            self.report.message = "Kein TRAVELPAYOUTS_TOKEN hinterlegt – Quelle nicht abgefragt."

    @property
    def enabled(self) -> bool:
        return bool(self.token)

    def _get(self, params: dict) -> list[dict]:
        if self.auth_failed:
            return []
        p = {"currency": "eur", "market": "de", "sorting": "price", "limit": 1000, "token": self.token}
        p.update(params)
        self.report.requests += 1
        for attempt in range(3):
            try:
                r = self.http.get(API, params=p, timeout=30, headers={"X-Access-Token": self.token})
                if r.status_code == 429:
                    time.sleep(5 * (attempt + 1))
                    continue
                if r.status_code in (401, 403):
                    self.auth_failed = True
                    self.report.fail(f"HTTP {r.status_code}: Token wird abgelehnt – Antwort: {r.text[:160]}")
                    self.report.message = ("Travelpayouts lehnt den Token ab (HTTP %d). Bitte TRAVELPAYOUTS_TOKEN prüfen "
                                           "(Profil → API token) und bei Travelpayouts das Aviasales-Programm verbinden." % r.status_code)
                    return []
                if r.status_code != 200:
                    self.report.fail(f"HTTP {r.status_code} {p.get('origin')}->{p.get('destination')}: {r.text[:120]}")
                    return []
                js = r.json()
                if not js.get("success", True):
                    self.report.fail(f"{p.get('origin')}->{p.get('destination')}: {js.get('error')}")
                    return []
                time.sleep(self.pause)
                return js.get("data") or []
            except (requests.RequestException, ValueError) as e:
                if attempt == 2:
                    self.report.fail(f"{p.get('origin')}->{p.get('destination')}: {e}")
                time.sleep(2)
        self.report.fail(f"{p.get('origin')}->{p.get('destination')}: zu viele Anfragen (429)")
        return []

    # -- Hin- und Rückflug -------------------------------------------------
    def roundtrips(self, origin: str, dest: str, s: dict) -> list[Offer]:
        p_from, p_to = date.fromisoformat(s["period_from"]), date.fromisoformat(s["period_to"])
        dep_months = months_between(p_from, p_to)
        ret_months = months_between(p_from + timedelta(days=s["stay_min"]), p_to + timedelta(days=s["stay_max"]))
        offers: list[Offer] = []
        for dm in dep_months:
            for rm in ret_months:
                if rm < dm:
                    continue
                rows = self._get({"origin": origin, "destination": dest, "departure_at": dm,
                                  "return_at": rm, "one_way": "false", "direct": "false"})
                for row in rows:
                    o = self._row_to_offer(row, s)
                    if o:
                        offers.append(o)
        return offers

    def _row_to_offer(self, row: dict, s: dict) -> Offer | None:
        dep, ret = parse_dt(row.get("departure_at")), parse_dt(row.get("return_at"))
        if not dep or not ret or not row.get("price"):
            return None
        dd, rd = dep.date(), ret.date()
        if not (s["period_from"] <= dd.isoformat() <= s["period_to"]):
            return None
        stay = (rd - dd).days
        if not (s["stay_min"] <= stay <= s["stay_max"]):
            return None
        o = Offer(
            source=self.name, kind="roundtrip",
            origin=row.get("origin_airport") or row.get("origin"),
            destination=row.get("destination_airport") or row.get("destination"),
            return_from=row.get("destination_airport") or row.get("destination"),
            return_to=row.get("origin_airport") or row.get("origin"),
            depart_date=dd.isoformat(), return_date=rd.isoformat(),
            price_pp=float(row["price"]),
            airlines=[row["airline"]] if row.get("airline") else [],
            stops_out=row.get("transfers"), stops_back=row.get("return_transfers"),
            duration_out_min=row.get("duration_to"), duration_back_min=row.get("duration_back"),
            provider="Aviasales", booking_url=booking_url(row.get("link")),
            legs=[{"from": row.get("origin_airport"), "to": row.get("destination_airport"),
                   "depart": row.get("departure_at"), "flight": f"{row.get('airline','')}{row.get('flight_number','')}"},
                  {"from": row.get("destination_airport"), "to": row.get("origin_airport"),
                   "depart": row.get("return_at")}],
            notes=["Zwischengespeicherter Preis aus Aviasales-Suchen der letzten Tage – vor Buchung bestätigen."],
        )
        return o

    # -- Einzelstrecken (für Open Jaw und getrennte Tickets) --------------
    def oneways(self, origin: str, dest: str, months: list[str]) -> list[dict]:
        out = []
        for m in months:
            for row in self._get({"origin": origin, "destination": dest, "departure_at": m,
                                  "one_way": "true", "direct": "false"}):
                dep = parse_dt(row.get("departure_at"))
                if not dep or not row.get("price"):
                    continue
                dur = row.get("duration_to") or row.get("duration")
                arr = dep + timedelta(minutes=int(dur)) if dur else None
                out.append({
                    "from": row.get("origin_airport") or origin,
                    "to": row.get("destination_airport") or dest,
                    "dep": dep, "arr": arr, "price": float(row["price"]),
                    "airline": row.get("airline"), "stops": row.get("transfers"),
                    "duration": dur, "flight": f"{row.get('airline','')}{row.get('flight_number','')}",
                    "url": booking_url(row.get("link")),
                })
        return out
