import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radar.config import merged_settings
from radar.search import Planner

class TP:
    enabled = True
    def __init__(s): s.report = None
def r(f, t, dep, dur, price):
    return {"from": f, "to": t, "dep": dep, "arr": dep + timedelta(minutes=dur), "price": price, "airline": "XX",
            "stops": 0, "duration": dur, "flight": "XX1", "url": "u"}
def test_chain():
    p = Planner(merged_settings({}), TP(), TP(), {})
    d = datetime(2027, 9, 5, 6, 0, tzinfo=timezone.utc)
    first = {("MUC", "IST"): [r("MUC", "IST", d, 150, 60)]}
    second = {("IST", "MNL"): [r("IST", "MNL", d + timedelta(minutes=150 + 240), 700, 250),
                               r("IST", "MNL", d + timedelta(minutes=150 + 60), 700, 200)]}
    out = p._chain(first, second)
    assert len(out) == 1 and out[0]["price"] == 310 and out[0]["risk"]["level"] == "mittel", out
    print("ok", out[0]["risk"])
test_chain()
