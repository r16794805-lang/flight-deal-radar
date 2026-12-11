"""Suchlogik: Abflughäfen, flexible Daten, Open Jaw, getrennte Tickets, Live-Prüfung."""
from __future__ import annotations

import logging
from datetime import date, timedelta

from .config import DESTINATIONS, HUBS, nearby_airports
from .sources.base import Offer
from .sources.travelpayouts import months_between

log = logging.getLogger("radar.search")

COUNTRY_GROUPS = {}
for _c, (_n, _country) in DESTINATIONS.items():
    COUNTRY_GROUPS.setdefault(_country, []).append(_c)


def _risk(minutes: int) -> tuple[str, str]:
    if minutes < 180:
        return "hoch", f"nur {minutes // 60} h {minutes % 60:02d} min zum Umsteigen auf ein separates Ticket"
    if minutes < 360:
        return "mittel", f"{minutes // 60} h {minutes % 60:02d} min Puffer zwischen getrennten Tickets"
    return "niedrig", f"{minutes // 60} h {minutes % 60:02d} min Puffer (lange Wartezeit, evtl. Übernachtung)"


class Planner:
    def __init__(self, settings: dict, tp, serp, state: dict):
        self.s = settings
        self.tp, self.serp, self.state = tp, serp, state
        self.airports = nearby_airports(settings)
        self.near = [a["code"] for a in self.airports if a["ring"] == "near"]
        self.ext = [a["code"] for a in self.airports if a["ring"] == "extended"]
        self.dests = list(settings["destinations"])
        p_from = date.fromisoformat(settings["period_from"])
        p_to = date.fromisoformat(settings["period_to"])
        self.p_from, self.p_to = p_from, p_to
        self.dep_months = months_between(p_from, p_to)
        self.ret_months = months_between(p_from + timedelta(days=settings["stay_min"]),
                                         p_to + timedelta(days=settings["stay_max"]))
        self.log: list[str] = []
        self.serp_jobs_done: set = set()

    # ------------------------------------------------------------------
    def run(self, serp_budget: int) -> list[Offer]:
        offers: list[Offer] = []
        if self.tp.enabled:
            self.tp.report.status = "running"
            for o in self.near + self.ext:
                for d in self.dests:
                    offers += self.tp.roundtrips(o, d, self.s)
            self.log.append(f"Aviasales Hin+Rück: {len(offers)} Treffer aus {len(self.near + self.ext)} Abflughäfen × {len(self.dests)} Zielen")
            if self.s.get("open_jaw") or self.s.get("separate_tickets"):
                offers += self._oneway_combos()
        if self.serp.enabled and serp_budget > 0:
            offers += self._serp_probes(offers, serp_budget)
        return offers

    # ------------------------------------------------------------------
    def _oneway_combos(self) -> list[Offer]:
        s, tp = self.s, self.tp
        origins = self.near
        out_direct = {}   # (O, X) -> rows
        back_direct = {}  # (Y, O') -> rows
        for o in origins:
            for d in self.dests:
                out_direct[(o, d)] = tp.oneways(o, d, self.dep_months)
                back_direct[(d, o)] = tp.oneways(d, o, self.ret_months)

        # Abschnitte: Liste von dicts {from,to,date,price,parts:[rows],risk}
        out_opts, back_opts = [], []
        for rows in out_direct.values():
            out_opts += [{"from": r["from"], "to": r["to"], "date": r["dep"].date(), "price": r["price"],
                          "parts": [r], "risk": None} for r in rows]
        for rows in back_direct.values():
            back_opts += [{"from": r["from"], "to": r["to"], "date": r["dep"].date(), "price": r["price"],
                           "parts": [r], "risk": None} for r in rows]

        if s.get("separate_tickets"):
            hubs = list(HUBS)
            o_h = {(o, h): tp.oneways(o, h, self.dep_months) for o in origins[:5] for h in hubs}
            h_x = {(h, d): tp.oneways(h, d, self.dep_months) for h in hubs for d in self.dests}
            x_h = {(d, h): tp.oneways(d, h, self.ret_months) for d in self.dests for h in hubs}
            h_o = {(h, o): tp.oneways(h, o, self.ret_months) for h in hubs for o in origins[:5]}
            out_opts += self._chain(o_h, h_x)
            back_opts += self._chain(x_h, h_o)
            self.log.append("Getrennte Tickets über " + ", ".join(hubs) + " geprüft")

        # günstigste je (from,to,date)
        def best(opts):
            b = {}
            for x in opts:
                k = (x["from"], x["to"], x["date"])
                if k not in b or x["price"] < b[k]["price"]:
                    b[k] = x
            return list(b.values())

        out_opts, back_opts = best(out_opts), best(back_opts)
        combos: dict[tuple, Offer] = {}
        back_by_date: dict = {}
        for ib in back_opts:
            back_by_date.setdefault(ib["date"], []).append(ib)
        for ob in out_opts:
            if not (self.p_from <= ob["date"] <= self.p_to):
                continue
            cands = []
            for st in range(s["stay_min"], s["stay_max"] + 1):
                cands += back_by_date.get(ob["date"] + timedelta(days=st), [])
            for ib in cands:
                if ib["to"] not in origins:
                    continue
                separate = bool(ob["risk"] or ib["risk"])
                if not separate and not s.get("open_jaw"):
                    continue
                kind = "separate" if separate else "openjaw"
                k = (kind, ob["from"], ob["to"], ib["from"], ib["to"])
                price = ob["price"] + ib["price"]
                if k in combos and combos[k].price_pp <= price:
                    continue
                combos[k] = self._combo_offer(kind, ob, ib, price)
        res = list(combos.values())
        self.log.append(f"Einzelticket-Kombinationen (Open Jaw / getrennte Tickets): {len(res)}")
        return res

    def _chain(self, first: dict, second: dict) -> list[dict]:
        out = []
        min_conn = int(self.s.get("min_connection_minutes", 180))
        by_hub = {}
        for (h, _dest), rows in second.items():
            by_hub.setdefault(h, []).extend(rows)
        for (a, h), rows in first.items():
            for r1 in rows:
                if not r1["arr"]:
                    continue
                for r2 in by_hub.get(h, []):
                    gap = (r2["dep"] - r1["arr"]).total_seconds() / 60
                    if gap < min_conn or gap > 26 * 60:
                        continue
                    level, text = _risk(int(gap))
                    out.append({"from": r1["from"], "to": r2["to"], "date": r1["dep"].date(),
                                "price": r1["price"] + r2["price"], "parts": [r1, r2],
                                "risk": {"level": level, "text": f"{HUBS.get(h, h)}: {text}",
                                         "minutes": int(gap)}})
        return out

    def _combo_offer(self, kind, ob, ib, price) -> Offer:
        parts = ob["parts"] + ib["parts"]
        airlines = []
        for p in parts:
            if p.get("airline") and p["airline"] not in airlines:
                airlines.append(p["airline"])
        risks = [x["risk"] for x in (ob, ib) if x["risk"]]
        dur_out = sum(int(p["duration"] or 0) for p in ob["parts"]) or None
        dur_back = sum(int(p["duration"] or 0) for p in ib["parts"]) or None
        if ob["risk"] and ob["parts"][0]["arr"]:
            dur_out = int((ob["parts"][-1]["arr"] - ob["parts"][0]["dep"]).total_seconds() / 60) if ob["parts"][-1]["arr"] else dur_out
        if ib["risk"] and ib["parts"][-1]["arr"]:
            dur_back = int((ib["parts"][-1]["arr"] - ib["parts"][0]["dep"]).total_seconds() / 60)
        notes = [f"{len(parts)} einzeln zu buchende Tickets (Aviasales-Cache) – jeden Preis einzeln bestätigen."]
        if kind == "openjaw" and ob["to"] == ib["from"]:
            notes.append("Zwei Einzelflüge statt Hin- und Rückflug.")
        if risks:
            notes.append("Getrennte Tickets: Verpasst du den Anschluss, verfällt das Folgeticket ohne Ersatz.")
        return Offer(
            source="travelpayouts", kind=kind, origin=ob["from"], destination=ob["to"],
            return_from=ib["from"], return_to=ib["to"], depart_date=ob["date"].isoformat(),
            return_date=ib["date"].isoformat(), price_pp=round(price, 2), airlines=airlines,
            stops_out=sum(int(p["stops"] or 0) for p in ob["parts"]) + len(ob["parts"]) - 1,
            stops_back=sum(int(p["stops"] or 0) for p in ib["parts"]) + len(ib["parts"]) - 1,
            duration_out_min=dur_out, duration_back_min=dur_back,
            provider="Aviasales (mehrere Tickets)", booking_url=parts[0]["url"],
            legs=[{"from": p["from"], "to": p["to"], "depart": p["dep"].isoformat(),
                   "arrive": p["arr"].isoformat() if p["arr"] else None, "flight": p["flight"],
                   "price": p["price"], "url": p["url"]} for p in parts],
            risk=" · ".join(f"Risiko {r['level']}: {r['text']}" for r in risks) or None,
            notes=notes,
        )

    # ------------------------------------------------------------------
    def serp_slots(self) -> list[tuple[str, str, str]]:
        """Rotierende Liste aller (Hinflug, Rückflug, Ländergruppe) – deckt den Monat über mehrere Tage ab."""
        groups = [c for c, codes in COUNTRY_GROUPS.items() if any(x in self.dests for x in codes)]
        stays = sorted({self.s["stay_min"], (self.s["stay_min"] + self.s["stay_max"]) // 2, self.s["stay_max"]})
        slots = []
        d = self.p_from
        while d <= self.p_to:
            for st in stays:
                for g in groups:
                    slots.append((d.isoformat(), (d + timedelta(days=st)).isoformat(), g))
            d += timedelta(days=3)
        # gleichmäßig verteilen: jeder Lauf deckt andere Daten, Dauern und Länder ab
        import math
        n = len(slots)
        stride = next((k for k in range(max(2, n // 7), n) if math.gcd(k, n) == 1), 1) if n > 2 else 1
        return [slots[(i * stride) % n] for i in range(n)]

    def _serp_probes(self, offers: list[Offer], budget: int) -> list[Offer]:
        origins = self.near[:7]
        probed = self.state.setdefault("serp_probed", {})
        today = date.today().isoformat()
        jobs: list[tuple[str, str, str]] = []

        # 1) Die günstigsten Cache-Treffer live gegenprüfen
        seen = set()
        for o in sorted((x for x in offers if x.kind == "roundtrip"), key=lambda x: x.price_pp):
            country = DESTINATIONS.get(o.destination, (None, None))[1]
            if not country:
                continue
            job = (o.depart_date, o.return_date, country)
            if job in seen:
                continue
            seen.add(job)
            last = probed.get("|".join(job))
            if last and (date.fromisoformat(today) - date.fromisoformat(last)).days < 3:
                continue
            jobs.append(job)
            if len(jobs) >= (budget + 1) // 2:
                break
        # 2) Rest: rotierend den ganzen Monat abtasten
        slots = self.serp_slots()
        cur = int(self.state.get("serp_cursor", 0))
        i = 0
        while len(jobs) < budget and slots and i < len(slots):
            job = slots[(cur + i) % len(slots)]
            i += 1
            if job not in jobs:
                jobs.append(job)
        self.state["serp_cursor"] = (cur + i) % max(1, len(slots))

        res = []
        for out_d, ret_d, country in jobs:
            dests = [c for c in COUNTRY_GROUPS[country] if c in self.dests]
            found = self.serp.search(origins, dests, out_d, ret_d, self.s)
            probed["|".join((out_d, ret_d, country))] = today
            self.serp_jobs_done.add((out_d, ret_d, country))
            res += found
        # alte Einträge aufräumen
        for k in list(probed):
            if (date.fromisoformat(today) - date.fromisoformat(probed[k])).days > 30:
                del probed[k]
        self.log.append(f"Google Flights live: {len(jobs)} Abfragen ({', '.join(f'{a}→{b} {c}' for a, b, c in jobs)}), {len(res)} Treffer")
        return res
