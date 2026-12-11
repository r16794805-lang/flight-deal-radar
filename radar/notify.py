"""Benachrichtigungen: GitHub-Issue (E-Mail von GitHub) und optional ntfy.sh-Push."""
from __future__ import annotations

import logging
import os

import requests

log = logging.getLogger("radar.notify")


def pick_alerts(offers: list[dict], settings: dict, alerted: dict) -> list[dict]:
    res = []
    for o in offers:
        hit = o["score"] >= int(settings.get("alert_score") or 101)
        ap = float(settings.get("alert_price_pp") or 0)
        if ap and o["price_pp"] <= ap:
            hit = True
        if not hit:
            continue
        prev = alerted.get(o["key"])
        if prev and o["price_pp"] > prev * 0.95:
            continue
        res.append(o)
    return res[:5]


def send(alerts: list[dict], adults: int, page_url: str) -> list[str]:
    if not alerts:
        return []
    done = []
    lines = [f"- {o['origin']}→{o['destination']} · {o['depart_date']} bis {o['return_date']} · "
             f"{round(o['price_pp'])} € p.P. ({round(o['price_pp'] * adults)} € für {adults}) · Score {o['score']}"
             for o in alerts]
    title = f"Flug-Deal: ab {round(alerts[0]['price_pp'])} € p.P. ({alerts[0]['origin']}→{alerts[0]['destination']})"
    body = "\n".join(lines) + f"\n\nDetails im Radar: {page_url}"

    tok, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if tok and repo:
        try:
            r = requests.post(f"https://api.github.com/repos/{repo}/issues", timeout=20,
                              headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"},
                              json={"title": title, "body": body, "labels": ["deal-alert"]})
            if r.status_code < 300:
                done.append("GitHub-Issue (E-Mail)")
            else:
                log.warning("Issue fehlgeschlagen: %s %s", r.status_code, r.text[:200])
        except requests.RequestException as e:
            log.warning("Issue fehlgeschlagen: %s", e)
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        try:
            requests.post(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), timeout=20,
                          headers={"Title": title.encode("utf-8"), "Click": page_url, "Priority": "high"})
            done.append("ntfy-Push")
        except requests.RequestException as e:
            log.warning("ntfy fehlgeschlagen: %s", e)
    return done
