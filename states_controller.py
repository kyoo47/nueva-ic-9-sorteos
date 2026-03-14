#!/usr/bin/env python3
# States API for remote controller (CORS enabled)
import os, json, re
from datetime import datetime, timedelta, time as d_time, date
from pathlib import Path
from zoneinfo import ZoneInfo
from flask import Flask, request, jsonify
from flask_cors import CORS

TZ = ZoneInfo("America/New_York")
BASE = Path(__file__).resolve().parent
SITE = (BASE / "site").resolve()
SITE.mkdir(parents=True, exist_ok=True)
STATES_JSON = (SITE / "states.json").resolve()

ALLOWED_STATES = [
    "Georgia Morning","Georgia Evening","Georgia Night",
    "New Jersey Day","New Jersey Night",
    "Connecticut Day","Connecticut Night",
    "Florida Day","Florida Night",
    "Pennsylvania Day","Pennsylvania Night",
    "New York Day","New York Night",
]

def now_et():
    return datetime.now(TZ)

def load_states():
    if not STATES_JSON.exists():
        return []
    try:
        data = json.loads(STATES_JSON.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def atomic_write(path: Path, payload):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

def only_digits(s: str, n: int) -> str:
    if not s: return ""
    return re.sub(r"\D+", "", str(s))[:n]

def clamp_time_str(s: str) -> d_time:
    # expects "HH:MM"
    try:
        hh, mm = s.split(":")
        return d_time(hour=max(0,min(23,int(hh))), minute=max(0,min(59,int(mm))))
    except Exception:
        return d_time(10, 0)

def draw_dt_et(day: str, hhmm: str) -> datetime:
    # day: "today" | "yesterday"
    base = now_et().date()
    if (day or "").lower() == "yesterday":
        base = base - timedelta(days=1)
    tt = clamp_time_str(hhmm)
    return datetime.combine(base, tt, TZ)

def make_id(state: str, segment: str, when_iso: str) -> str:
    return f"{state}|{segment}|{when_iso}"

def sanitize_item_in(item: dict) -> dict:
    state = (item.get("state") or "").strip()
    segment = (item.get("segment") or state).strip()
    day = (item.get("day") or "today").strip().lower()
    time_str = (item.get("time") or "10:00").strip()

    pick3 = only_digits(item.get("pick3"), 3)
    pick4 = only_digits(item.get("pick4"), 4)

    # Enforce allowed states
    if state not in ALLOWED_STATES:
        raise ValueError(f"invalid state: {state}")

    if day not in ("today","yesterday"):
        day = "today"

    dt = draw_dt_et(day, time_str)
    when_iso = dt.isoformat()

    return {
        "id": make_id(state, segment, when_iso),
        "state": state,
        "segment": segment or state,
        "type": day,                       # today | yesterday
        "draw_time_et": when_iso,
        "pick3": pick3,                    # "" or 3 digits
        "pick4": pick4,                    # "" or 4 digits
    }

def upsert(items_in: list) -> int:
    data = load_states()
    index = { (e.get("id") or ""): i for i, e in enumerate(data) }
    changed = 0
    now_iso = now_et().isoformat(timespec="seconds")

    for raw in items_in:
        try:
            item = sanitize_item_in(raw)
        except ValueError:
            # skip invalid state
            continue

        rec = {
            "id": item["id"],
            "state": item["state"],
            "segment": item["segment"],
            "type": item["type"],
            "draw_time_et": item["draw_time_et"],
            "pick3": item["pick3"],
            "pick4": item["pick4"],
            "created_at": now_iso,
            "updated_at": now_iso,
        }

        if item["id"] in index:
            i = index[item["id"]]
            # update existing
            old = data[i]
            old["pick3"] = rec["pick3"]
            old["pick4"] = rec["pick4"]
            old["segment"] = rec["segment"]
            old["type"] = rec["type"]
            old["updated_at"] = now_iso
            changed += 1
        else:
            data.append(rec)
            index[item["id"]] = len(data) - 1
            changed += 1

    # sort by draw time ascending, then state
    data.sort(key=lambda e: (e.get("draw_time_et",""), e.get("state","")))
    atomic_write(STATES_JSON, data)
    return changed

def update_one(rec_id: str, pick3: str, pick4: str):
    data = load_states()
    idx = { (e.get("id") or ""): i for i, e in enumerate(data) }
    if rec_id not in idx:
        return None
    i = idx[rec_id]
    e = data[i]
    p3 = only_digits(pick3, 3)
    p4 = only_digits(pick4, 4)
    e["pick3"] = p3
    e["pick4"] = p4
    e["updated_at"] = now_et().isoformat(timespec="seconds")
    atomic_write(STATES_JSON, data)
    return e

def delete_one(rec_id: str) -> bool:
    data = load_states()
    new_data = [e for e in data if (e.get("id") or "") != rec_id]
    if len(new_data) == len(data):
        return False
    atomic_write(STATES_JSON, new_data)
    return True

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}})

@app.get("/api/states/health")
def health():
    items = load_states()
    return jsonify({
        "ok": True,
        "now_et": now_et().isoformat(timespec="seconds"),
        "file": str(STATES_JSON),
        "count": len(items),
    })

@app.post("/api/states/batch")
def api_batch():
    try:
        payload = request.get_json(force=True) or {}
        items = payload.get("items") or []
        if not isinstance(items, list):
            return jsonify({"ok": False, "error": "items must be a list"}), 400
        count = upsert(items)
        return jsonify({"ok": True, "count": count})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400

@app.get("/api/states/list")
def api_list():
    items = load_states()
    return jsonify({"ok": True, "items": items})

@app.post("/api/states/update")
def api_update():
    payload = request.get_json(force=True) or {}
    rec_id = (payload.get("id") or "").strip()
    if not rec_id:
        return jsonify({"ok": False, "error": "id required"}), 400
    entry = update_one(rec_id, payload.get("pick3",""), payload.get("pick4",""))
    if not entry:
        return jsonify({"ok": False, "error": "not found"}), 404
    return jsonify({"ok": True, "entry": entry})

@app.post("/api/states/delete")
def api_delete():
    payload = request.get_json(force=True) or {}
    rec_id = (payload.get("id") or "").strip()
    if not rec_id:
        return jsonify({"ok": False, "error": "id required"}), 400
    ok = delete_one(rec_id)
    if not ok:
        return jsonify({"ok": False, "error": "not found"}), 404
    return jsonify({"ok": True})

@app.post("/api/states/clear_all")
def api_clear():
    payload = request.get_json(force=True) or {}
    if payload.get("confirm") != "YES":
        return jsonify({"ok": False, "error": "confirmation required"}), 400
    atomic_write(STATES_JSON, [])
    return jsonify({"ok": True})

if __name__ == "__main__":
    # 127.0.0.1:5100
    app.run(host="127.0.0.1", port=5100, debug=False, threaded=True)
