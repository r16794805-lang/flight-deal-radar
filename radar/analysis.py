"""Deal-Score, Preisverlauf und Auswertungen."""
from __future__ import annotations

import statistics
from datetime import date

from .config import DESTINATIONS

WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def _lin(x, good, bad):
    """100 bei x<=good, 0 bei x>=bad."""
    if x <= good:
        return 100.0
    if x >= bad:
        return 0.0
    return 100.0 * (bad - x) / (bad - good)


def score_offers(offers: list[dict], history: dict) -> None:
    """Deal-Score 0–100. Der Preis dominiert; Reisezeit spielt (bewusst) keine Rolle.

    Bestandteile (fehlende werden herausgerechnet):
      45 % Rang im aktuellen Markt (Anteil teurerer Angebote)
      25 % absolutes Preisniveau Europa–Südostasien (≤ 380 € = 100, ≥ 950 € = 0)
      15 % Google-Preiseinschätzung (typische Spanne), falls vorhanden
      15 % Vergleich mit dem bisherigen Tiefstpreis dieser Strecke
    Abzüge: getrennte Tickets mit hohem Risiko −10, mittel −5.
    """
    prices = sorted(o["price_pp"] for o in offers)
    n = len(prices)
    route_min = {}
    for h in history.values():
        rk = h.get("route")
        if rk:
            route_min[rk] = min(route_min.get(rk, 1e9), h["min_price"])
    by_dest = {}
    for o in offers:
        by_dest.setdefault(o["destination"], []).append(o["price_pp"])
    med_dest = {d: statistics.median(v) for d, v in by_dest.items()}

    for o in offers:
        p = o["price_pp"]
        parts = []
        if n > 1:
            pricier = n - sum(1 for x in prices if x <= p)
            parts.append(("Marktrang", 45, 100.0 * pricier / (n - 1)))
        parts.append(("Preisniveau", 25, _lin(p, 380, 950)))
        ins = o.get("insights") or {}
        typ = ins.get("typical") or []
        if len(typ) == 2 and typ[1] > typ[0]:
            parts.append(("Google-Spanne", 15, _lin(p, typ[0] * 0.9, typ[1])))
        rmin = route_min.get(route_key(o))
        if rmin:
            parts.append(("Verlauf", 15, max(0.0, min(100.0, 100 - (p - rmin) / rmin * 300))))
        wsum = sum(w for _, w, _ in parts)
        sc = sum(w * v for _, w, v in parts) / wsum
        penalty = 0
        if o.get("risk"):
            penalty = 10 if "Risiko hoch" in o["risk"] else 5
        sc = max(0, min(100, round(sc - penalty)))
        o["score"] = sc
        o["score_parts"] = [{"name": a, "weight": w, "value": round(v)} for a, w, v in parts]
        if penalty:
            o["score_parts"].append({"name": "Ticket-Risiko", "weight": 0, "value": -penalty})
        m = med_dest.get(o["destination"])
        o["outlier"] = bool(m and len(by_dest[o["destination"]]) >= 4 and p <= 0.8 * m)


def route_key(o: dict) -> str:
    return f"{o['origin']}-{o['destination']}"


def update_history(history: dict, offers: list[dict], run_date: str) -> None:
    active = set()
    for o in offers:
        k = o["key"]
        active.add(k)
        p = round(o["price_pp"], 2)
        h = history.get(k)
        if not h:
            history[k] = {"route": route_key(o), "first_price": p, "first_seen": run_date,
                          "current": p, "min_price": p, "min_date": run_date,
                          "last_change": None, "points": [[run_date, p]], "last_seen": run_date}
            o["change"] = {"type": "new"}
            continue
        if abs(p - h["current"]) >= 1:
            h["last_change"] = {"date": run_date, "from": h["current"], "to": p}
            o["change"] = {"type": "down" if p < h["current"] else "up", "from": h["current"]}
        else:
            o["change"] = None
        h["current"] = p
        if p < h["min_price"]:
            h["min_price"], h["min_date"] = p, run_date
        if h["points"] and h["points"][-1][0] == run_date:
            h["points"][-1][1] = p
        else:
            h["points"].append([run_date, p])
        h["points"] = h["points"][-120:]
        h["last_seen"] = run_date
    # nicht mehr gesehene Einträge nach 60 Tagen entfernen
    today = date.fromisoformat(run_date)
    for k in list(history):
        if k not in active and (today - date.fromisoformat(history[k]["last_seen"])).days > 21:
            del history[k]
    if len(history) > 2500:
        for k in sorted(history, key=lambda k: history[k]["last_seen"])[: len(history) - 2500]:
            if k not in active:
                del history[k]
    for o in offers:
        h = history[o["key"]]
        o["hist"] = {k: h[k] for k in ("first_price", "first_seen", "min_price", "min_date", "last_change")}


def insights(offers: list[dict], airports: list[dict]) -> dict:
    ap = {a["code"]: a for a in airports}
    by_origin, by_dest, by_wd, by_day, by_stay = {}, {}, {}, {}, {}
    for o in offers:
        p = o["price_pp"]
        by_origin[o["origin"]] = min(by_origin.get(o["origin"], 1e9), p)
        by_dest[o["destination"]] = min(by_dest.get(o["destination"], 1e9), p)
        wd = date.fromisoformat(o["depart_date"]).weekday()
        by_wd.setdefault(wd, []).append(p)
        by_day[o["depart_date"]] = min(by_day.get(o["depart_date"], 1e9), p)
        by_stay[o["stay_days"]] = min(by_stay.get(o["stay_days"], 1e9), p)
    ref = by_origin.get("MUC") or (min(by_origin.values()) if by_origin else None)
    return {
        "origins": sorted([{"code": c, "name": ap.get(c, {}).get("name", c), "km": ap.get(c, {}).get("road_km"),
                            "ring": ap.get(c, {}).get("ring"), "min": round(v),
                            "delta_vs_muc": round(v - ref) if ref else None} for c, v in by_origin.items()],
                          key=lambda x: x["min"]),
        "destinations": sorted([{"code": c, "name": DESTINATIONS.get(c, (c, ""))[0],
                                 "country": DESTINATIONS.get(c, ("", ""))[1], "min": round(v)}
                                for c, v in by_dest.items()], key=lambda x: x["min"]),
        "weekdays": [{"day": WEEKDAYS[w], "min": round(min(v)), "median": round(statistics.median(v)), "n": len(v)}
                     for w, v in sorted(by_wd.items())],
        "days": [{"date": d, "min": round(v)} for d, v in sorted(by_day.items())],
        "stays": [{"days": d, "min": round(v)} for d, v in sorted(by_stay.items())],
    }
