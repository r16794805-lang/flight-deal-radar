"""Offline-Test mit nachgebauten API-Antworten (nur Test, nie in der App angezeigt)."""
import json, os, random, sys, tempfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

class Resp:
    def __init__(self, js, code=200): self._js, self.status_code, self.text = js, code, json.dumps(js)[:200]
    def json(self): return self._js

class FakeHTTP:
    def __init__(self): self.rng = random.Random(1); self.calls = 0
    def get(self, url, params=None, timeout=None, headers=None):
        self.calls += 1
        p = params
        if "travelpayouts" in url:
            rows = []
            for i in range(3):
                dep = datetime(2027, 9, self.rng.randint(1, 28), self.rng.randint(6, 22), 0)
                row = {"origin": p["origin"], "destination": p["destination"], "origin_airport": p["origin"],
                       "destination_airport": p["destination"], "price": self.rng.randint(180, 900),
                       "airline": self.rng.choice(["TK", "QR", "EK", "VN"]), "flight_number": "123",
                       "departure_at": dep.isoformat() + "+02:00", "transfers": self.rng.randint(0, 2),
                       "duration_to": self.rng.randint(300, 1400), "link": "/search/X?t=1"}
                if p["one_way"] == "false":
                    row["return_at"] = (dep + timedelta(days=self.rng.randint(8, 20))).isoformat() + "+07:00"
                    row["return_transfers"] = 1; row["duration_back"] = 900
                rows.append(row)
            return Resp({"success": True, "data": rows})
        o = p["departure_id"].split(",")[0]; d = p["arrival_id"].split(",")[0]
        it = {"flights": [{"departure_airport": {"id": o, "time": p["outbound_date"] + " 10:00"},
                           "arrival_airport": {"id": "IST", "time": p["outbound_date"] + " 14:00"}, "airline": "Turkish Airlines", "flight_number": "TK 1"},
                          {"departure_airport": {"id": "IST", "time": p["outbound_date"] + " 16:00"},
                           "arrival_airport": {"id": d, "time": p["outbound_date"] + " 23:00"}, "airline": "Turkish Airlines", "flight_number": "TK 2"}],
              "layovers": [{"duration": 120, "id": "IST"}], "total_duration": 1100, "price": 612}
        return Resp({"best_flights": [it], "other_flights": [], "price_insights": {"lowest_price": 612, "typical_price_range": [650, 900]},
                     "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights?x"}})

def test_full_run(monkeypatch=None):
    tmp = tempfile.mkdtemp()
    os.environ.update({"RADAR_DATA": tmp, "APP_PASSWORD": "test-pw", "TRAVELPAYOUTS_TOKEN": "x", "SERPAPI_KEY": "y", "RADAR_TRIGGER": "manual"})
    import importlib, radar.run as run
    importlib.reload(run)
    fake = FakeHTTP()
    import requests
    orig = requests.Session
    requests.Session = lambda: fake
    import radar.sources.travelpayouts as tpm; tpm.Travelpayouts.__init__.__defaults__  # noqa
    try:
        tpm_pause = tpm.Travelpayouts.__init__
        def init(self, token, session=None, pause=0.0): tpm_pause(self, token, session, 0.0)
        tpm.Travelpayouts.__init__ = init
        assert run.main() == 0
        assert run.main() == 0   # zweiter Lauf -> Historie
    finally:
        requests.Session = orig
    from radar.crypto import derive_key, decrypt_json
    meta = json.load(open(f"{tmp}/meta.json"))
    st = decrypt_json(derive_key("test-pw", meta["salt"]), json.load(open(f"{tmp}/radar.enc")))
    offers = st["offers"]
    assert offers and all(0 <= o["score"] <= 100 for o in offers)
    assert offers == sorted(offers, key=lambda o: o["price_pp"])
    kinds = {o["kind"] for o in offers}
    print("calls", fake.calls, "offers", len(offers), "kinds", kinds, "status", st["last_run"]["status"])
    print("sources", [(s["name"], s["status"], s["requests"]) for s in st["sources"][:2]])
    print(st["last_run"]["log"])
    print("top", offers[0]["origin"], offers[0]["destination"], offers[0]["price_pp"], offers[0]["score"], offers[0]["score_parts"])
    assert "roundtrip" in kinds
    json.dump(st, open("/tmp/sample_state.json", "w"))
    return tmp

if __name__ == "__main__":
    test_full_run()
