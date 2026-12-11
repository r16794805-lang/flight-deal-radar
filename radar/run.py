"""Einstiegspunkt für einen Suchlauf (GitHub Actions: python -m radar.run)."""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import analysis, notify
from .config import AIRPORTS, merged_settings
from .crypto import ITERATIONS, decrypt_json, derive_key, encrypt_json, new_salt
from .search import Planner
from .sources.serpapi_gf import SerpApiGoogleFlights
from .sources.travelpayouts import Travelpayouts

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("radar")

DATA = Path(os.environ.get("RADAR_DATA", "docs/data"))
CRON_HOURS = 3          # Workflow prüft alle 3 Stunden, ob ein Lauf fällig ist
CRON_MINUTE = 17

NOT_QUERIED = [
    {"name": "Skyscanner", "status": "not_queried", "message": "API nur für kommerzielle Partner (Antrag, > 100.000 Nutzer). Prüflink auf jeder Karte."},
    {"name": "Kayak / Momondo", "status": "not_queried", "message": "Keine öffentliche API für Privatpersonen. Prüflinks auf jeder Karte."},
    {"name": "Kiwi.com (Tequila)", "status": "not_queried", "message": "Keine Neuregistrierung möglich. Prüflink auf jeder Karte."},
    {"name": "ITA Matrix", "status": "not_queried", "message": "Keine API, automatisierte Abfragen nicht erlaubt. Link zur manuellen Suche."},
    {"name": "Amadeus Self-Service", "status": "not_queried", "message": "Am 17.07.2026 vom Anbieter abgeschaltet."},
]


def utcnow():
    return datetime.now(timezone.utc)


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def write_json(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), "utf-8")


def next_cron_after(t: datetime) -> datetime:
    c = t.replace(minute=CRON_MINUTE, second=0, microsecond=0)
    c = c.replace(hour=(c.hour // CRON_HOURS) * CRON_HOURS)
    while c <= t:
        c += timedelta(hours=CRON_HOURS)
    return c


def main() -> int:
    t0 = time.time()
    trigger = os.environ.get("RADAR_TRIGGER", "manual")
    password = os.environ.get("APP_PASSWORD")
    if not password:
        log.error("APP_PASSWORD fehlt – bitte als GitHub-Secret anlegen.")
        return 2

    meta = read_json(DATA / "meta.json") or {}
    if not meta.get("salt"):
        meta = {"salt": new_salt(), "iterations": ITERATIONS, "v": 1}
        write_json(DATA / "meta.json", meta)
    key = derive_key(password, meta["salt"], meta.get("iterations", ITERATIONS))

    # Passwort-Prüfwert, damit die Webseite ein falsches Passwort sofort erkennt
    chk = read_json(DATA / "check.enc")
    try:
        assert chk and decrypt_json(key, chk).get("ok")
    except Exception:
        write_json(DATA / "check.enc", encrypt_json(key, {"ok": True}))

    box = read_json(DATA / "settings.enc")
    user_settings = {}
    if box:
        try:
            user_settings = decrypt_json(key, box)
        except Exception:
            log.warning("settings.enc nicht lesbar (Passwort geändert?) – nutze Voreinstellungen.")
    settings = merged_settings(user_settings)
    if not box:
        write_json(DATA / "settings.enc", encrypt_json(key, settings))

    state = {}
    box = read_json(DATA / "radar.enc")
    if box:
        try:
            state = decrypt_json(key, box)
        except Exception:
            log.warning("radar.enc nicht lesbar (Passwort geändert?) – starte mit leerer Historie.")
    now = utcnow()

    # Häufigkeit: geplante Läufe nur, wenn fällig
    if trigger == "schedule":
        last = state.get("last_auto_at")
        if last:
            due = datetime.fromisoformat(last) + timedelta(hours=float(settings["frequency_hours"])) - timedelta(minutes=45)
            if now < due:
                log.info("Kein Lauf fällig (nächster ab %s).", due.isoformat())
                return 0

    tp = Travelpayouts(os.environ.get("TRAVELPAYOUTS_TOKEN"))
    serp = SerpApiGoogleFlights(os.environ.get("SERPAPI_KEY"))

    month = now.strftime("%Y-%m")
    usage = state.setdefault("serp_usage", {})
    used = int(usage.get(month, 0))
    override = os.environ.get("SERP_OVERRIDE")
    per_run = int(override) if override not in (None, "") else int(settings["serpapi_per_run"])
    serp_budget = max(0, min(per_run, int(settings["serpapi_monthly_budget"]) - used))
    if serp.enabled and serp_budget == 0:
        serp.report.status = "skipped"
        serp.report.message = f"Monatsbudget erreicht ({used}/{settings['serpapi_monthly_budget']} Abfragen)."

    planner = Planner(settings, tp, serp, state)
    raw = []
    fatal = None
    try:
        raw = planner.run(serp_budget)
    except Exception as e:  # noqa: BLE001 – Lauf soll Status sauber speichern
        log.exception("Suchlauf abgebrochen")
        fatal = f"{type(e).__name__}: {e}"
    usage[month] = used + serp.report.requests
    for r in (tp.report, serp.report):
        r.finish()

    airports = planner.airports
    ring = {a["code"]: a for a in airports}

    # Filtern, deduplizieren
    offers = {}
    for o in raw:
        d = o.to_dict()
        if d["origin"] not in ring and d["origin"] in AIRPORTS:
            continue
        ms = int(settings["max_stops"])
        if (d["stops_out"] or 0) > ms or (d["stops_back"] or 0) > ms:
            continue
        if settings["max_budget_pp"] and d["price_pp"] > float(settings["max_budget_pp"]):
            continue
        a = ring.get(d["origin"])
        d["origin_km"] = a["road_km"] if a else None
        d["origin_ring"] = a["ring"] if a else "near"
        if d["key"] not in offers or d["price_pp"] < offers[d["key"]]["price_pp"]:
            offers[d["key"]] = d
    offers = list(offers.values())

    # Weiter entfernte Flughäfen nur bei erheblicher Ersparnis
    best_near = {}
    for d in offers:
        if d["origin_ring"] == "near":
            best_near[d["destination"]] = min(best_near.get(d["destination"], 1e9), d["price_pp"])
    overall_near = min(best_near.values()) if best_near else None
    kept = []
    for d in offers:
        if d["origin_ring"] == "extended":
            ref = best_near.get(d["destination"], overall_near)
            saving = (ref - d["price_pp"]) if ref else None
            if saving is None or saving < float(settings["extended_min_saving_eur"]):
                continue
            d["notes"].append(f"Weiter entfernt ({d['origin_km']} km), spart {round(saving)} € p.P. gegenüber dem besten nahen Flughafen.")
        kept.append(d)
    kept.sort(key=lambda x: x["price_pp"])
    rt = [d for d in kept if d["kind"] == "roundtrip"][:260]
    combo = [d for d in kept if d["kind"] != "roundtrip"][:140]
    offers = sorted(rt + combo, key=lambda x: x["price_pp"])

    history = state.setdefault("history", {})
    run_date = now.date().isoformat()
    for d in offers:
        d["seen_at"] = run_date

    # Live-Treffer früherer Läufe behalten (SerpApi tastet den Monat rotierend ab):
    # bis 7 Tage alt, solange dasselbe Datum/Land in diesem Lauf nicht neu abgefragt wurde.
    from .config import DESTINATIONS
    fresh_keys = {d["key"] for d in offers}
    carried = []
    for d in state.get("offers", []):
        if d.get("source") != "serpapi" or d["key"] in fresh_keys:
            continue
        seen = d.get("seen_at") or run_date
        if (now.date() - datetime.fromisoformat(seen).date()).days > 7:
            continue
        job = (d["depart_date"], d["return_date"], DESTINATIONS.get(d["destination"], ("", ""))[1])
        if job in planner.serp_jobs_done:
            continue
        if settings["max_budget_pp"] and d["price_pp"] > float(settings["max_budget_pp"]):
            continue
        if d["destination"] not in settings["destinations"]:
            continue
        d["carried"] = True
        carried.append(d)
    offers = sorted(offers + carried, key=lambda x: x["price_pp"])
    analysis.score_offers(offers, history)
    analysis.update_history(history, [d for d in offers if not d.get("carried")], run_date)
    for d in offers:
        if d.get("carried") and d["key"] in history:
            h = history[d["key"]]
            d["hist"] = {k: h[k] for k in ("first_price", "first_seen", "min_price", "min_date", "last_change")}

    any_ok = any(r.status in ("ok", "partial") for r in (tp.report, serp.report))
    if any_ok and offers:
        daily = state.setdefault("daily", [])
        best_by_dest = {}
        for d in offers:
            best_by_dest[d["destination"]] = min(best_by_dest.get(d["destination"], 1e9), round(d["price_pp"]))
        entry = {"date": run_date, "best": round(offers[0]["price_pp"]), "by_dest": best_by_dest}
        if daily and daily[-1]["date"] == run_date:
            daily[-1] = entry
        else:
            daily.append(entry)
        state["daily"] = daily[-365:]

    page_url = os.environ.get("RADAR_PAGE_URL", "")
    alerts_sent = []
    if any_ok:
        alerted = state.setdefault("alerted", {})
        alerts = notify.pick_alerts(offers, settings, alerted)
        alerts_sent = notify.send(alerts, settings["adults"], page_url)
        for o in alerts:
            alerted[o["key"]] = o["price_pp"]
            o["alerted"] = True

    if any_ok:
        state["offers"] = offers
        state["insights"] = analysis.insights(offers, airports)
        state["last_success_at"] = now.isoformat()
    if trigger == "schedule":
        state["last_auto_at"] = now.isoformat()

    last_auto = datetime.fromisoformat(state["last_auto_at"]) if state.get("last_auto_at") else now
    next_auto = next_cron_after(max(now, last_auto + timedelta(hours=float(settings["frequency_hours"])) - timedelta(minutes=45)))

    enabled = [r for r in (tp.report, serp.report) if r.status not in ("skipped", "not_queried")]
    if not any_ok:
        status = "error"
    elif fatal or any(r.status != "ok" for r in enabled):
        status = "partial"
    else:
        status = "ok"
    if not tp.enabled and not serp.enabled:
        status = "no_sources"
    run = {
        "at": now.isoformat(), "trigger": trigger, "seconds": round(time.time() - t0),
        "status": status, "fatal": fatal, "offers": len(offers) if any_ok else 0,
        "log": planner.log, "alerts": alerts_sent,
    }
    state["last_run"] = run
    state["runs"] = ([run] + state.get("runs", []))[:30]
    state["next_auto_at"] = next_auto.isoformat()
    state["sources"] = [tp.report.to_dict(), serp.report.to_dict()] + NOT_QUERIED
    state["serp_month"] = {"month": month, "used": usage[month], "budget": settings["serpapi_monthly_budget"]}
    state["airports"] = airports
    state["settings_used"] = settings
    if not any_ok:
        state.setdefault("offers", [])

    write_json(DATA / "radar.enc", encrypt_json(key, state))
    log.info("Fertig: %s, %d Angebote, %ss", status, len(offers), run["seconds"])
    for line in planner.log:
        log.info(line)
    for r in (tp.report, serp.report):
        log.info("%s: %s, %d Anfragen, %d Fehler %s", r.label, r.status, r.requests, r.errors, r.error_samples)
    return 0 if status in ("ok", "partial", "no_sources") else 1


if __name__ == "__main__":
    sys.exit(main())
