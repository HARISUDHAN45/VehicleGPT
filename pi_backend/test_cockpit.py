"""Run this file while the local cockpit is open. No simulator or live CAN needed."""
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request
from unittest.mock import Mock

from insights import decode, load_can, summarize

BASE = Path(__file__).resolve().parent
http = build_opener(ProxyHandler({}))
url = "http://127.0.0.1:5000/"


def call(path, data=None):
    payload = None if data is None else json.dumps(data).encode()
    req = Request(url + path, payload, {"Content-Type": "application/json"})
    with http.open(req, timeout=60) as f:
        return json.load(f)


def check_can():
    frames = [
        {"can_id":"7E8", "data":"03410d5000000000"},
        {"can_id":"18FEF103", "data":"0000500000000000"},
    ]
    assert decode(frames[0]) == ("OBD-II", 80)
    assert decode(frames[1]) == ("J1939", 80)
    assert decode({"can_id":"18FEF103", "data":"00FFFF0000000000"}) is None
    assert decode({"can_id":"7E8", "data":"03410D"}) is None
    fixture = Mock()
    fixture.open.return_value = io.StringIO("invalid\n" + "\n".join(
        json.dumps(dict(f, timestamp="2026-01-01 12:01:30", vehicle_id=v))
        for f in frames for v in ("24","43")))
    recordings = defaultdict(list)
    load_can(fixture, recordings)
    assert len(recordings) == 4
    assert all("speed only" in summarize(r,"ADAS","Latest") for r in recordings.values())
    print("PASS synthetic OBD-II and J1939 road speed, unavailable data and isolation", flush=True)


def check_http():
    with http.open(url, timeout=10) as f:
        assert b"Night Drive" in f.read()
    with http.open(url+"windshield.js", timeout=10) as f:
        assert b"project(" in f.read()
    with (BASE / "live_vehicle_telemetry.csv").open(encoding="utf-8-sig") as f:
        allrows = list(csv.DictReader(f))
    cases = [
        ("What is my current ADAS status?", "ADAS/Latest"),
        ("Did ADAS disengage because of a camera drop, CAN delay or driver override?", "ADAS/Explain"),
        ("What is my battery temperature?", "Battery temperature/Latest"),
        ("When did ADAS disengage?", "ADAS/Events"),
        ("Show my battery temperature trend", "Battery temperature/Trend"),
        ("Find unusual speed readings", "Speed/Anomalies"),
        ("Summarize my drive", "All/Summary"),
        ("Show historical battery charge", "Charge/Trend"),
        ("Why did my range drop?", "Range/Explain"),
    ]
    errors = []
    for vid in ("43","24","30"):
        rows = sorted((r for r in allrows if r["vehicle_id"] == vid),key=lambda r:r["timestamp"])
        last = rows[-1]
        s = call("api/telemetry?vehicle_id="+vid)
        assert s["vehicle_id"]==vid and s["timestamp"]==last["timestamp"]
        assert s["samples"]==len(rows) and s["active_dtc"]==last["active_dtc"]
        for name, field, label in [("speed","speed_kmh","Speed"), ("soc","battery_soc_pct","Charge"),
                                  ("temp","battery_temp_c","Battery temperature"), ("range","estimated_range_km","Range")]:
            assert s[name] == float(last[field])
            samples = [e[1] for e in s["series"][label]]
            values = [float(r[field]) for r in rows]
            assert (min(samples),max(samples)) == (min(values),max(values))
        print("PASS vehicle",vid,"gauges, timestamps, chart extrema",flush=True)
        if vid == "30":
            continue
        for question, expected in (cases if vid=="43" else cases[:3]):
            t = perf_counter()
            reply = call("api/query", dict(vehicle_id=vid,query=question))
            elapsed = perf_counter()-t
            answer = reply["response"]
            route = reply["route"]
            assert reply["vehicle_id"]==vid and reply["timestamp"]==last["timestamp"]
            assert "driver override unrecorded" not in answer
            valid = expected == route
            if expected=="ADAS/Latest":
                valid &= answer == "ADAS status "+last["adas_status"]+"."
            if expected=="Battery temperature/Latest":
                valid &= answer == f"Battery temperature {float(last['battery_temp_c']):g} °C."
            if expected.startswith("ADAS/") and expected!="ADAS/Latest":
                flags = [r for r in rows if r["adas_disengagement_flag"]=="1"]
                valid &= f"{len(flags)} of {len(rows)} rows" in answer
                if flags:
                    valid &= flags[-1]["timestamp"] in answer
            if expected=="ADAS/Explain":
                valid &= "no trigger" in answer or "no flagged" in answer
            if expected=="Battery temperature/Trend":
                valid &= f"peak {max(float(r['battery_temp_c']) for r in rows):g}" in answer
            if expected=="Speed/Anomalies":
                valid &= "outlier samples" in answer
            if not valid:
                errors.append((question,expected,route))
            print("PASS" if valid else "CHECK",vid,route,f"{elapsed:.3f} s",flush=True)
    day = "2026-12-22"
    s = call("api/telemetry?vehicle_id=24&date="+day)
    assert s["timestamp"] == max(r["timestamp"] for r in allrows if r["vehicle_id"]=="24" and r["timestamp"].startswith(day))
    reply = call("api/query",dict(vehicle_id="24",date=day,query="temperature",topic="Battery temperature",mode="Trend"))
    assert reply["timestamp"]==s["timestamp"] and reply["via"]=="Selected"
    for path,body in [("api/query",dict(vehicle_id="999",query="speed")),("api/telemetry?vehicle_id=999",None),("api/telemetry?vehicle_id=43&date="+day,None)]:
        try:
            call(path,body)
        except HTTPError as e:
            assert e.code==404
        else:
            raise AssertionError(path)
    print("PASS date selection, manual analysis, missing dates and unknown vehicles",flush=True)
    assert not errors, errors


if __name__ == "__main__":
    check_can()
    check_http()
