"""Gemeinsame Typen für Flugquellen. Neue Quellen implementieren `Source`."""
from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict


@dataclass
class Leg:
    origin: str
    destination: str
    depart: str            # ISO lokal, z.B. 2027-09-10T13:05
    arrive: str | None = None
    airline: str | None = None
    stops: int | None = None
    duration_min: int | None = None


@dataclass
class Offer:
    source: str                 # "travelpayouts" | "serpapi"
    kind: str                   # "roundtrip" | "openjaw" | "separate"
    origin: str
    destination: str            # Zielflughafen (Hinflug)
    return_from: str            # Abflughafen Rückflug (bei Open Jaw anders)
    return_to: str
    depart_date: str            # YYYY-MM-DD
    return_date: str
    price_pp: float             # EUR pro Person, wie von der Quelle gemeldet
    airlines: list[str] = field(default_factory=list)
    stops_out: int | None = None
    stops_back: int | None = None
    duration_out_min: int | None = None
    duration_back_min: int | None = None
    baggage: str = "unbekannt – vor Buchung prüfen"
    provider: str = ""
    booking_url: str = ""
    found_at: str | None = None        # wann die Quelle den Preis gesehen hat
    legs: list[dict] = field(default_factory=list)
    risk: str | None = None            # Hinweis bei getrennten Tickets
    notes: list[str] = field(default_factory=list)
    insights: dict | None = None       # z.B. Google typical_price_range

    @property
    def stay_days(self) -> int:
        from datetime import date
        return (date.fromisoformat(self.return_date) - date.fromisoformat(self.depart_date)).days

    def key(self) -> str:
        al = "+".join(sorted(set(self.airlines))) or "?"
        return "|".join([self.source, self.kind, self.origin, self.destination, self.return_from,
                         self.return_to, self.depart_date, self.return_date, al])

    def to_dict(self) -> dict:
        d = asdict(self)
        d["stay_days"] = self.stay_days
        d["key"] = self.key()
        return d


@dataclass
class SourceReport:
    name: str
    label: str
    status: str = "not_queried"       # ok | partial | error | not_queried | skipped
    requests: int = 0
    errors: int = 0
    offers: int = 0
    message: str = ""
    error_samples: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.time)

    def fail(self, msg: str):
        self.errors += 1
        if len(self.error_samples) < 5:
            self.error_samples.append(msg[:300])

    def finish(self):
        if self.requests == 0:
            if self.status == "not_queried":
                return
        elif self.errors == 0:
            self.status = "ok"
        elif self.errors < self.requests:
            self.status = "partial"
        else:
            self.status = "error"

    def to_dict(self):
        d = asdict(self)
        d.pop("started")
        return d
