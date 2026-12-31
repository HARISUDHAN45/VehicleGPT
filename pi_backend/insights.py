"""Read-only recording cache, chart data and deterministic telemetry evidence."""
import csv
import json
import math
import os
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, quantiles
from threading import Lock
from time import time

BASE = Path(__file__).resolve().parent
CSV_FILE = Path(os.getenv("VEHICLEGPT_CSV", BASE / "live_vehicle_telemetry.csv")).expanduser()
CAN_FILE = Path(os.getenv("VEHICLEGPT_CAN", CSV_FILE.with_name("can_frames.jsonl"))).expanduser()
MAX_AGE = int(os.getenv("VEHICLEGPT_MAX_AGE_SECONDS", "120"))
MAX_GAP = 5  # Do not infer a transition across a gap longer than five seconds.


class SelectionError(ValueError):
    pass


def stamp(text):
    # Preserve recorder wall-clock dates and file order for equal timestamps.
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt.isoformat(sep=" ")


def number(row, field):
    try:
        value = float(row[field])
        if math.isfinite(value):
            return value
    except (KeyError, ValueError, TypeError):
        pass
    return None


class Recording:
    """Consume complete lines only. Immutable per-request list slices isolate concurrent queries."""
    def __init__(self, csv_file=CSV_FILE, can_file=CAN_FILE):
        self.csv = Path(csv_file)
        self.can = Path(can_file)
        self.lock = Lock()
        self.car = {}
        self.bus = {}
        self.version = self.bus_version = None
        self.offset = 0
        self.updated = {}
        self.skipped = 0

    def _refresh(self):
        with self.csv.open("rb") as f:
            st = os.fstat(f.fileno())
            version = (st.st_ino, st.st_size, st.st_mtime_ns)
            if self.version != version:
                append = (self.version is not None and self.version[0] == version[0]
                          and st.st_size > self.version[1] and self.offset > 0)
                if append:
                    # Detect replacement in place even when the file ID has not changed.
                    f.seek(max(0, self.offset - 128))
                    append = f.read(min(128, self.offset)) == self.tail
                f.seek(self.offset if append else 0)
                body = f.read(max(0, st.st_size - f.tell()))
                end = body.rfind(b"\n") + 1
                offset = (self.offset if append else 0) + end
                data = body[:end].decode("utf-8-sig").splitlines()
                if not append:
                    if not data:
                        raise ValueError("Recording header unavailable")
                    columns = next(csv.reader([data.pop(0)]))
                    if not {"vehicle_id","timestamp"}.issubset(columns) or len(set(columns)) != len(columns):
                        raise ValueError("Invalid recording header")
                else:
                    columns = self.columns
                delta = defaultdict(list)
                skipped = self.skipped if append else 0
                for line in data:
                    try:
                        fields = next(csv.reader([line], strict=True))
                        if len(fields) != len(columns):
                            raise ValueError("Incomplete row")
                        r = dict(zip(columns, fields))
                        vid = r["vehicle_id"].strip()
                        if not vid or ":" in vid or len(vid) > 96:
                            raise ValueError("Invalid ID")
                        r["vehicle_id"] = vid
                        r["timestamp"] = stamp(r["timestamp"])
                        delta[vid].append(r)
                    except (ValueError, csv.Error, StopIteration):
                        skipped += 1
                if not append:
                    self.car, self.updated = {}, {}
                for vid, chunk in delta.items():
                    rows = self.car.setdefault(vid, [])
                    if append and chunk[-1]["timestamp"] >= (rows[-1]["timestamp"] if rows else ""):
                        self.updated[vid] = st.st_mtime
                    rows.extend(chunk)
                    n = len(rows) - len(chunk)
                    if (not append or (n and rows[n-1]["timestamp"] > chunk[0]["timestamp"])
                            or any(a["timestamp"] > b["timestamp"] for a,b in zip(chunk,chunk[1:]))):
                        rows.sort(key=lambda r:r["timestamp"])
                f.seek(max(0, offset-128))
                self.tail = f.read(min(128, offset))
                self.version, self.offset, self.columns, self.skipped = version, offset, columns, skipped
        try:
            st = self.can.stat()
            version = (st.st_ino, st.st_size, st.st_mtime_ns)
        except FileNotFoundError:
            version = None
        if version != self.bus_version:
            bus = defaultdict(list)
            if version:
                load_can(self.can, bus)
                for rows in bus.values():
                    rows.sort(key=lambda r:r["timestamp"])
            self.bus, self.bus_version = bus, version

    def select(self, vehicle=None, day=None):
        with self.lock:
            self._refresh()
            groups = {**self.car, **self.bus}
            if not groups:
                raise OSError("No complete telemetry samples")
            vid = str(vehicle) if vehicle is not None else max(self.car or self.bus,
                         key=lambda k:groups[k][-1]["timestamp"])
            if vid not in groups:
                raise SelectionError("Unknown vehicle")
            rows = groups[vid]
            dates = sorted({r["timestamp"][:10] for r in rows})
            if day is not None and day not in dates:
                raise SelectionError("No records for that date")
            selected = [r for r in rows if day is None or r["timestamp"][:10] == day]
            now = time()
            age = now - datetime.fromisoformat(selected[-1]["timestamp"]).timestamp()
            fresh = (vid in self.updated and selected[-1] is rows[-1] and
                     0 <= now - self.updated[vid] <= MAX_AGE and 0 <= age <= MAX_AGE)
            source = ("CARLA" if vid in self.car else vid.split(":")[0])
            meta = dict(vehicle_id=vid, vehicles=sorted(groups), dates=dates, date=day,
                        start=selected[0]["timestamp"], timestamp=selected[-1]["timestamp"],
                        samples=len(selected), is_stale=not fresh, source=source,
                        state="recent append" if fresh else "recorded")
            return selected, meta



def decode(frame):
    """Return road speed from one recorded CAN frame, or ignore unsupported frames."""
    can_id = int(frame["can_id"], 16)
    raw = bytes.fromhex(frame["data"])
    if 0x7e8 <= can_id <= 0x7ef and raw[:3] == bytes.fromhex("03 41 0D") and 4 <= len(raw) <= 8:
        return "OBD-II", raw[3]
    if 0 <= can_id <= 0x1fffffff and (can_id >> 8) & 0x3ffff == 0xfef1 and len(raw) == 8:
        value = int.from_bytes(raw[1:3], "little")
        if value < 0xfb00:
            return "J1939", value / 256
    return None


def load_can(path, records):
    if not path.is_file():
        return
    with path.open(encoding="utf-8-sig") as source:
        for line in source:
            try:
                frame = json.loads(line)
                result = decode(frame)
                if not result:
                    continue
                protocol, speed = result
                stamp = datetime.strptime(frame["timestamp"], "%Y-%m-%d %H:%M:%S")
                if type(frame["vehicle_id"]) not in (str, int):
                    continue
                vehicle = str(frame["vehicle_id"]).strip()
                if not vehicle or ":" in vehicle:
                    continue
                key = f"{protocol}:{vehicle}:{int(frame['can_id'],16):X}"
                records[key].append(dict(timestamp=str(stamp), vehicle_id=key, speed_kmh=str(speed)))
            except (KeyError, ValueError, TypeError):
                continue



METRICS = {
    "Speed": ("speed_kmh", "Speed", "km/h"),
    "Battery temperature": ("battery_temp_c", "Battery temperature", "°C"),
    "Charge": ("battery_soc_pct", "Battery charge", "%"),
    "Range": ("estimated_range_km", "Estimated range", "km"),
}
# Display-only plausibility check for this passenger-car recording.
SPEED_REVIEW = 350


def envelope(rows, key):
    """Downsample by row, preserving endpoints and both extrema of each block."""
    values = [(i, n, r["timestamp"]) for i, r in enumerate(rows)
              if (n := number(r, key)) is not None]
    if not values:
        return []
    step = max(1, (len(values)+119)//120)
    points = {values[0], values[-1]}
    for start in range(0, len(values), step):
        chunk = values[start:start+step]
        points.add(min(chunk, key=lambda p:p[1]))
        points.add(max(chunk, key=lambda p:p[1]))
    return sorted(points)


def snapshot(rows, meta):
    last = rows[-1]
    speed = number(last, "speed_kmh")
    return dict(**meta, speed=speed, soc=number(last, "battery_soc_pct"),
                temp=number(last, "battery_temp_c"), range=number(last, "estimated_range_km"),
                adas=last.get("adas_status"), active_dtc=last.get("active_dtc"),
                series={k: envelope(rows, spec[0]) for k,spec in METRICS.items()},
                review_speed=speed is not None and speed > SPEED_REVIEW)


LIMITS = {
    "speed": ("speed_kmh", "km/h", 0, SPEED_REVIEW),
    "charge": ("battery_soc_pct", "%", 0, 100),
    "temperature": ("battery_temp_c", "°C", -50, 120),
    "range": ("estimated_range_km", "km", 0, 2500),
    "energy": ("energy_consumption_kwh", "kWh", 0, 1000),
    "throttle": ("throttle", "", 0, 1), "brake": ("brake", "", 0, 1),
    "steering": ("steer", "", -1, 1), "gear": ("gear", "", -1, 20),
    "x": ("location_x", "", -1e7, 1e7), "y": ("location_y", "", -1e7, 1e7),
    "z": ("location_z", "", -1e7, 1e7)
}
TEXT = {"ADAS":"adas_status", "environment":"driving_environment", "faults":"active_dtc"}
TRIGGERS = {"camera":"camera_drop", "CAN":"can_delay", "override":"driver_override"}


def reading(row, key):
    field, unit, low, high = LIMITS[key]
    raw = number(row, field)
    return raw if raw is not None and low <= raw <= high else None


def fmt(value, key):
    if value is None:
        return "unavailable"
    unit = LIMITS[key][1]
    return f"{value:.10g}" + (("" if unit in ("%", "") else " ")+unit)


def categorical(row, key):
    text = row.get(TEXT[key], "").strip().upper()
    if key == "ADAS" and text not in {"ACTIVE","INACTIVE","ENGAGED","DISENGAGED","OFF","ON","DISABLED","ENABLED"}:
        return None
    if key == "faults" and not re.fullmatch(r"NONE|[PCBU][0-9A-F]{4}(?:_[A-Z0-9_]{1,64})?",text):
        return None
    if key == "environment" and text not in {"CITY","HIGHWAY","RURAL","URBAN","SUBURBAN","RESIDENTIAL"}:
        return None
    return text


def edges(rows):
    """Only count observed 0-to-1 transitions within continuous, scoped samples."""
    rises, flagged, uncertain, previous, ts = [], 0, 0, None, None
    for i, row in enumerate(rows):
        flag = number(row, "adas_disengagement_flag")
        t = datetime.fromisoformat(row["timestamp"])
        if flag == 1:
            flagged += 1
            if previous is None or (t-ts).total_seconds() > MAX_GAP:
                uncertain += 1
            elif previous == 0:
                rises.append(i)
        previous = flag if flag in (0, 1) else None
        ts = t
    return rises, flagged, uncertain


def event_window(rows, i):
    out = []
    t = datetime.fromisoformat(rows[i]["timestamp"])
    for j in range(max(0,i-2),min(len(rows),i+2)):
        row = rows[j]
        if abs((datetime.fromisoformat(row["timestamp"])-t).total_seconds()) > MAX_GAP:
            continue
        out.append(dict(offset=j-i, time=row["timestamp"], speed=fmt(reading(row,"speed"), "speed"),
                        ADAS=categorical(row,"ADAS"), fault=categorical(row,"faults"),
                        brake=reading(row,"brake"), throttle=reading(row,"throttle")))
    return out


def describe_event(rows, task, result):
    facts, notes = result["facts"], result["notes"]
    if not any(number(r,"adas_disengagement_flag") in (0,1) for r in rows):
        facts.append(["missing","ADAS flags"])
        return
    rises, flags, uncertain = edges(rows)
    result.update(episodes=len(rises), flagged_rows=flags, uncertain_starts=uncertain)
    if task in ("count","events","summary") or not rises:
        facts.append(["episodes", str(len(rises))])
        row_word = "row" if flags == 1 else "rows"
        notes.append(f"{flags} flagged {row_word} in {len(rows)} samples. Only observed 0→1 changes within {MAX_GAP} s count. "
                     "Repeated toggles may overcount physical events and gaps may hide them.")
        if uncertain:
            notes.append(f"Excluded flagged starts without continuous prior data • {uncertain}.")
        if task == "events" and rises:
            notes.append("Most recent starts • " + ", ".join(rows[i]["timestamp"] for i in rises[-3:]))
    if rises:
        i = rises[-1]
        result["window"] = event_window(rows, i)
        prev, at = rows[i-1], rows[i]
        if task in ("before", "cause", "events"):
            if task == "before":
                for key in ("ADAS", "speed", "faults"):
                    value = fmt(reading(prev,key),key) if key=="speed" else categorical(prev,key)
                    if value and value != "unavailable":
                        facts.append(["prior_"+key,value])
            notes.append(f"Last observed start • {at['timestamp']} • speed {fmt(reading(at,'speed'),'speed')} • "
                         f"fault code {categorical(at,'faults') or 'unavailable'}.")
            notes.append(f"Previous sample • {prev['timestamp']} • brake input {fmt(reading(prev,'brake'),'brake')} "
                         f"→ {fmt(reading(at,'brake'),'brake')} at the flag. File order breaks timestamp ties.")
            if reading(at,"speed") is None or reading(prev,"speed") is None:
                notes.append("Missing or implausible speed excluded from event context.")
    if task == "cause":
        # Co-occurrence of a DTC, braking or a status change is not proof of a cause.
        missing = [name for name, key in TRIGGERS.items()
                   if not any(r.get(key, "").strip() for r in rows)]
        result["missing_trigger_fields"] = missing
        facts.insert(0, ["uncertain", "ADAS"])
        if missing:
            names = {"camera":"camera drop", "CAN":"CAN delay", "override":"driver override"}
            notes.insert(0,"No recorded signals for " + ", ".join(names[k] for k in missing) + ".")


def measure(rows, key, task, result):
    facts, notes = result["facts"], result["notes"]
    field = LIMITS[key][0]
    if field not in rows[-1]:
        facts.append(["missing",key])
        return
    if task == "latest":
        v = reading(rows[-1],key)
        if v is None:
            if number(rows[-1], field) is not None:
                facts.append(["invalid",key])
                notes.append(f"Latest {key} failed the plausibility check. No earlier value substituted.")
            else:
                facts.append(["missing",key])
        else:
            facts.append([key,fmt(v,key)])
        return
    valid = [(i,x) for i,r in enumerate(rows) if (x:=reading(r,key)) is not None]
    if len(valid) != len(rows):
        notes.append(f"{key.capitalize()} • {len(rows)-len(valid)} missing or implausible samples excluded.")
    if not valid:
        facts.append(["missing",key])
        return
    vals = [x for _,x in valid]
    first,last = vals[0],vals[-1]
    stats = dict(first=first,last=last,minimum=min(vals),maximum=max(vals),
                 average=round(mean(vals),3),count=len(vals),
                 start=rows[valid[0][0]]["timestamp"], end=rows[valid[-1][0]]["timestamp"])
    result["stats"][key] = stats
    if task == "outliers":
        if len(vals)<4:
            facts.append(["missing",key+" outliers"])
            notes.append("At least four valid samples are required.")
            return
        q1,_,q3 = quantiles(vals,method="inclusive")
        band = 1.5*(q3-q1)
        hits = [(i,x) for i,x in valid if x<q1-band or x>q3+band]
        facts.append(["outliers", key, str(len(hits))])
        stats["outliers"] = len(hits)
        notes.append("The 1.5 × IQR rule highlights statistical outliers only. It cannot diagnose faults.")
        if hits:
            i,x = hits[-1]
            notes.append(f"Last outlier • {rows[i]['timestamp']} • {fmt(x,key)}.")
        return
    if len(vals)==1 or first==last:
        facts.append(["single" if len(vals)==1 else "unchanged",key,fmt(last,key)])
    else:
        facts.append(["up" if last>first else "down",key,fmt(first,key),fmt(last,key)])
    if task in ("trend","summary"):
        notes.append(f"{key.capitalize()} • low {fmt(min(vals),key)}, high {fmt(max(vals),key)}, "
                     f"sample mean {fmt(round(mean(vals),2),key)}.")


def retrieve(rows, signals, task):
    """All computations stay inside one vehicle/date selection. Never evaluate model text."""
    result = dict(facts=[], notes=[], stats={})
    facts, notes = result["facts"], result["notes"]
    if task in ("control","unsupported"):
        facts.append([task])
        return result
    selected = list(dict.fromkeys(signals))
    if "all" in selected or task=="summary":
        selected = ["speed","charge","temperature","range","ADAS","faults"] if "adas_status" in rows[-1] else ["speed"]
    if task in ("before","cause","count","events") and set(selected).intersection(["ADAS",*TRIGGERS]):
        describe_event(rows,task,result)
        if not facts:
            facts.append(["missing","previous sample"])
        return result
    if task=="cause" and "range" in selected:
        selected = ["range","charge"]
    for key in selected:
        if key in LIMITS:
            measure(rows,key,task,result)
        elif key in ("controls","location"):
            for part in (("brake","throttle","steering","gear") if key=="controls" else ("x","y","z")):
                measure(rows,part,"latest",result)
        elif key == "ADAS" and task=="summary":
            describe_event(rows,task,result)
        elif key in TEXT:
            val = categorical(rows[-1],key)
            facts.append([key,val] if val else ["missing",key])
            if task in ("events","count","summary","trend"):
                changes = [(b["timestamp"], categorical(b,key)) for a,b in zip(rows,rows[1:])
                           if a.get(TEXT[key])!=b.get(TEXT[key]) and categorical(b,key)]
                notes.append(f"Recorded changes in {key} • {len(changes)}. " + " • ".join(t+" "+v for t,v in changes[-3:]))
        else:
            facts.append(["missing",key])
    if task=="cause":
        stats = result["stats"]
        if "range" in stats and "charge" in stats and all(stats[k]["last"] < stats[k]["first"] for k in ("range","charge")):
            facts.append(["association"])
        elif "range" in stats and stats["range"]["last"] >= stats["range"]["first"]:
            notes.append("There was no net range decrease in this selection.")
        else:
            facts.append(["uncertain","change"])
    if rows[0]["timestamp"][:10] != rows[-1]["timestamp"][:10] and task!="latest":
        notes.append("These dates can span separate drives.")
    if "adas_status" not in rows[-1] and any(f[0]=="missing" for f in facts):
        notes.append("This CAN recording contains road speed only.")
    return result

def summarize(rows, topic, mode):
    """Compatibility for the former offline evidence helper. The API uses retrieve()."""
    if "adas_status" not in rows[-1] and topic not in ("Speed","All"):
        return "This CAN recording contains road speed only."
    key = {"Charge":"charge","ADAS":"ADAS","Battery temperature":"temperature",
           "Fault codes":"faults"}.get(topic,topic.lower())
    info = retrieve(rows,[key],{"Anomalies":"outliers","Explain":"cause"}.get(mode, mode.lower()))
    return " ".join([" ".join(f) for f in info["facts"]] + info["notes"])
