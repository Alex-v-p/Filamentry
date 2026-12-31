"""Immutable observation recording for an offline client. No device transport."""
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

NAME = "Filamentry"
PORT = 8793
F = Path(__file__).resolve().parents[1] / "fixtures"
EPOCH = datetime(2026, 1, 15, 17, tzinfo=timezone.utc)

def read_csv(name):
    with (F / name).open(encoding="utf-8", newline="") as src:
        return list(csv.DictReader(src))

PROFILES = [
    dict(id="bench", profile="CC2 / CANVAS-style simulation", verified_hardware=False,
         read_only=True, supports=["telemetry", "simulated_camera", "channel_observations",
                                   "recorded_history", "simulated_alerts"]),
    dict(id="basic", profile="Generic observer", verified_hardware=False,
         read_only=True, supports=["telemetry"]),
]

# Synthetic external jobs. Similarity to sample library models never proves a link.
JOBS = {
    "A": dict(id="attempt-A", origin="external", label="Two-tone label",
              material_channels=[1, 2], nominal_duration_s=3600),
    "B": dict(id="attempt-B", origin="external", label="Test clip",
              material_channels=[1], nominal_duration_s=1800),
}

# Seconds since recording began, job, observed state, %, remaining seconds,
# nozzle °C, bed °C, active channel, independent camera observation.
# A missing telemetry packet intentionally supplies no fresh printer fields.
ROWS = [
    (   0, None, "idle",      None, None,  22, 22, None, "empty"),
    (  60, "A",  "printing",     0, 3600, 235, 75, 1,    "normal"),
    ( 660, "A",  "printing",    18, 3000, 234, 75, 2,    "reflection"),
    ( 960, "A",  "printing",    24, 2700, 235, 76, 1,    "normal"),
    (1260, "A",  "printing",    28, 3300, 205, 75, 1,    "unavailable"),
    (1560, None, None,        None, None, None, None, None, "normal"),
    (1860, "A",  "printing",    47, 2050, 236, 75, 2,    "loose_strands"),
    (1890, "A",  "printing",    48, 2020, 235, 75, 2,    "loose_strands"),
    (1980, None, None,        None, None, None, None, None, "unavailable"),
    (2160, "A",  "failed",      51, None, 176, 67, None, "loose_strands"),
    (3600, "B",  "printing",     0, 1800, 236, 75, 1,    "normal"),
    (4500, "B",  "printing",    50,  900, 235, 76, 1,    "normal"),
    (5400, "B",  "finished",   100,    0, 176, 68, None, "part"),
]

# Recorded suggestions, not inference. Duplicate findings share an incident key.
FINDINGS = {
    2: ("reflection-A", "possible_lift", 0.53, "Glare near a corner. Inspect the next frame."),
    6: ("strands-A", "possible_extrusion_failure", 0.83, "Loose strands above the part."),
    7: ("strands-A", "possible_extrusion_failure", 0.90, "Loose strands in another frame."),
}

def stamp(seconds):
    return (EPOCH + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")

def slots(active):
    # These are labels manually associated with channels, never measured inventory.
    return [
        dict(channel=n, label=label, colour=colour, condition=condition,
             active=active == n, source="synthetic_manual_mapping")
        for n, label, colour, condition in [
            (1, "Black A", "Black", "assigned"), (2, "White", "White", "assigned"),
            (3, None, None, "empty"), (4, None, None, "unknown")
        ]
    ]

def snapshot(step):
    sec, key, status, pct, eta, nozzle, bed, active, scene = ROWS[step]
    now = stamp(sec)
    available = scene != "unavailable"
    camera = dict(available=available, captured_at=now if available else None,
                  frame=f"/v1/bench/camera.svg?step={step}" if available else None)
    if status is None:
        prev = next(i for i in range(step-1, -1, -1) if ROWS[i][2] is not None)
        last = dict(step=prev, observed_at=stamp(ROWS[prev][0]),
                    age_s=sec-ROWS[prev][0], status=ROWS[prev][2],
                    job_id=JOBS[ROWS[prev][1]]["id"] if ROWS[prev][1] else None)
    else:
        last = None
    return dict(simulation=True, printer_id="bench", step=step, recorded_at=now,
                telemetry_available=status is not None, stale=status is None,
                last_known=last, status=status or "unknown", job=JOBS.get(key),
                progress_pct=pct, remaining_s=eta, eta_at=stamp(sec+eta) if eta is not None else None,
                temperatures=dict(nozzle_c=nozzle, bed_c=bed),
                channels=slots(active) if status else None, camera=camera)

def alerts(step):
    result = []
    for i in range(step+1):
        row = snapshot(i)
        def record(source, incident, kind, message, **extra):
            result.append(dict(id=f"{i}-{source}-{kind}", step=i, observed_at=row["recorded_at"],
                               job_id=row["job"]["id"] if row["job"] else None,
                               source=source, incident_id=incident, kind=kind,
                               message=message, simulation=True, **extra))
        if i in FINDINGS:
            incident, kind, score, message = FINDINGS[i]
            record("camera_fixture", incident, kind, message,
                   score=score, frame=row["camera"]["frame"], review_required=True)
        if i == 4:
            record("example_rule", "temp-A", "temperature_deviation",
                   "Nozzle 205 °C, down 30 °C from preceding observation.")
            record("example_rule", "eta-A", "finish_shift",
                   "Projected finish moved 15 minutes later since the preceding sample.")
        if not row["camera"]["available"]:
            record("availability", f"camera-{i}", "camera_unavailable", "No current frame.")
        if row["stale"]:
            record("availability", f"telemetry-{i}", "telemetry_unavailable", "No fresh telemetry.")
        if row["status"] in ("failed", "finished"):
            record("observed_status", "terminal-"+row["job"]["id"], row["status"],
                   "External job reported "+row["status"]+".")
    return result

def history(step):
    jobs = {}
    for i in range(step+1):
        snap = snapshot(i)
        if not snap["job"]:
            continue
        key = snap["job"]["id"]
        record = jobs.setdefault(key, dict(job=snap["job"], first_seen_at=snap["recorded_at"],
                                            actual_grams=None, model_revision=None))
        record.update(last_observed_at=snap["recorded_at"], last_observed_state=snap["status"])
    return list(jobs.values())

def frame(step):
    scene = ROWS[step][-1]
    if scene == "unavailable":
        return 503, {"reason":"camera_unavailable","step":step}, {}
    # Render the independent recorded camera. Never overlay missing telemetry.
    part = "" if scene=="empty" else """
    <rect x="215" y="215" width="207" height="72" rx="5" fill="#121720"/>
    <path d="M215 228H422 M215 237H422 M215 246H422" stroke="#f3f5ef" stroke-width="4"/>"""
    overlay = {
        "loose_strands": '<path d="M210 219Q420 80 350 229T400 143T315 177T200 140T410 179L450 257" fill="none" stroke="#ffd398" stroke-width="5"/>',
        "reflection": '<path d="M402 86L502 86L301 310L201 310Z" fill="#fff" opacity=".42"/>',
    }.get(scene,"")
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360">
    <rect width="640" height="360" fill="#182532"/>
    <text x="20" y="39" font-family="monospace" font-size="18" fill="#fff">SIMULATED CAMERA / {step:02d} / {stamp(ROWS[step][0])}</text>
    <path d="M130 186H510L609 308H31Z" fill="#8ca7bb"/>
    {part}{overlay}</svg>"""
    return 200, svg.encode(), {"Content-Type":"image/svg+xml"}

def route(method, path, q, body, headers):
    if method != "GET":
        return 405, {"reason":"read_only"}, {"Allow":"GET"}
    if path == "/v1/printers":
        return 200, PROFILES, {}
    if path == "/v1/basic":
        return 200, dict(simulation=True, printer_id="basic", status="idle",
                         telemetry_available=True, stale=False, channels=None,
                         temperatures=dict(nozzle_c=None, bed_c=None), camera=None), {}
    if path == "/v1/spools":
        return 200, read_csv("spools.csv"), {}
    if path == "/v1/plates":
        return 200, read_csv("plates.csv"), {}
    if path == "/v1/models":
        return 200, json.loads((F/"catalogue.json").read_text(encoding="utf-8")), {}
    if path == "/v1/bench/replay":
        return 200, [snapshot(i) for i in range(len(ROWS))], {}
    bench = "/v1/bench"
    if path in (bench, bench+"/camera.svg", bench+"/history", bench+"/alerts"):
        step = q.get("step", ["0"])
        if len(step)!=1 or step[0] not in {str(i) for i in range(len(ROWS))}:
            return 400, {"reason":f"step must be one integer between 0 and {len(ROWS)-1}"}, {}
        i = int(step[0])
        if path.endswith("/camera.svg"):
            return frame(i)
        if path.endswith("/history"):
            return 200, history(i), {}
        if path.endswith("/alerts"):
            return 200, alerts(i), {}
        return 200, snapshot(i), {}
    return 404, {"reason":"unknown endpoint"}, {}

def tests(call):
    from xml.etree import ElementTree as ET
    assert len(call("/v1/models")) >= 4
    before = call("/v1/spools")
    assert len(call("/v1/plates")) == 12 and len(before) == 5
    profiles = call("/v1/printers")
    assert len(profiles)==2 and all(p["read_only"] for p in profiles)
    assert call("/v1/basic")["temperatures"]["nozzle_c"] is None
    call("/v1/basic/camera.svg",expected=404)
    url = "/v1/bench"
    for path in (url, url+"/commands", "/v1/basic/commands", "/demo", "/v1/spools"):
        assert call(path, {}, 405) == {"reason":"read_only"}
    call(url+"/commands", expected=404)
    for invalid in ("-1","13","no","1&step=2"):
        call(url+"?step="+invalid,expected=400)
    series = call(url+"/replay")
    assert len(series)==13 and call(url)==series[0]
    assert series[1]["job"]["origin"]=="external" and series[1]["job"]["material_channels"]==[1,2]
    assert series[1]["channels"][0]["active"] and series[2]["channels"][1]["active"]
    assert series[2]["channels"][2]["condition"]=="empty" and series[2]["channels"][3]["condition"]=="unknown"
    for i,row in enumerate(series):
        assert row == call(url+f"?step={i}")
        image = url+f"/camera.svg?step={i}"
        if i in (4,8):
            assert not row["camera"]["available"]
            assert call(image,expected=503)["reason"]=="camera_unavailable"
        else:
            assert row["camera"]["frame"] == image
            content = call(image)
            assert b"SIMULATED CAMERA" in content and ET.fromstring(content).tag.endswith("svg")
        if i in (5,8):
            assert row["stale"] and row["status"]=="unknown" and row["last_known"]["step"]==i-1
            assert row["job"] is row["remaining_s"] is row["channels"] is row["progress_pct"] is None
        else:
            assert not row["stale"] and row["telemetry_available"]
    assert series[4]["temperatures"]["nozzle_c"]==205
    assert series[4]["eta_at"]=="2026-01-15T18:16:00Z"
    assert call(url+"/history?step=0")==[]
    assert call(url+"/history?step=8")[0]["last_observed_state"]=="printing"
    jobs = call(url+"/history?step=12")
    assert [j["last_observed_state"] for j in jobs]==["failed","finished"]
    assert all(j["actual_grams"] is None and j["model_revision"] is None for j in jobs)
    assert not call(url+"/alerts")
    events = call(url+"/alerts?step=12")
    assert len({a["id"] for a in events})==len(events)
    assert [a for a in events if a["step"]<=7]==call(url+"/alerts?step=7")
    assert [a["step"] for a in events if a["incident_id"]=="strands-A"]==[6,7]
    assert [a["step"] for a in events if a["kind"]=="failed"]==[9]
    assert call(url+"/alerts?step=12")==events and call("/v1/spools")==before
    assert call(url)==series[0]
