#!/usr/bin/env python3
# Run OCR at HH:11:00 and HH:41:00 ET (10:00–22:00; no 22:41)
import sys, json, time, subprocess
from pathlib import Path
from datetime import datetime, timedelta, date, time as dtime
from zoneinfo import ZoneInfo

# --- Settings ---
TZ    = ZoneInfo("America/New_York")
SLEEP = 0.5
BASE  = Path(__file__).resolve().parent

# OCR script discovery (site layout flexible)
CANDIDATES = [
    BASE / "screenshot_ocr.py",
    BASE / "site" / "screenshot_ocr.py",
    BASE.parent / "site" / "screenshot_ocr.py",
]
BOT = next((p.resolve() for p in CANDIDATES if p.exists()), None)
if BOT is None:
    raise SystemExit("ERROR: screenshot_ocr.py not found near scheduler.py")

# latest.json locations we accept (depending on layout)
LATEST_CANDIDATES = [
    BOT.parent / "latest.json",
    BOT.parent.parent / "site" / "latest.json",
]

LOG = (BASE / "schedule.log").resolve()

# --- Logging ---
def log(msg: str):
    ts = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

# --- Slot plan (:11 and :41 every hour in window) ---
def day_slots(d: date):
    slots = []
    for h in range(10, 23):   # 10..22
        slots.append(datetime(d.year, d.month, d.day, h, 11, 0, tzinfo=TZ))
    for h in range(10, 22):   # 10..21
        slots.append(datetime(d.year, d.month, d.day, h, 41, 0, tzinfo=TZ))
    slots.sort()
    return slots

def next_run(now: datetime):
    for t in day_slots(now.date()):
        if t > now:
            return t
    return day_slots((now + timedelta(days=1)).date())[0]

# --- Expected draw slot helper (matches your OCR bot logic) ---
def expected_draw_dt(now_et: datetime) -> datetime:
    """Floor to :00 or :30 within 10:00–22:00 ET."""
    if now_et.hour < 10:
        return datetime.combine(now_et.date(), dtime(10, 0), now_et.tzinfo)
    minute_slot = 0 if now_et.minute < 30 else 30
    dt = now_et.replace(minute=minute_slot, second=0, microsecond=0)
    if dt.hour < 10:
        dt = dt.replace(hour=10, minute=0)
    if dt.hour > 22 or (dt.hour == 22 and dt.minute > 0):
        dt = dt.replace(hour=22, minute=0)
    return dt

def read_latest():
    for p in LATEST_CANDIDATES:
        if p.exists():
            try:
                return p, json.loads(p.read_text(encoding="utf-8"))
            except Exception as e:
                return p, f"read error: {e}"
    return None, "not found"

def is_final_digits(v: str, n: int) -> bool:
    if not isinstance(v, str): return False
    if len(v) != n: return False
    return v.isdigit()

def validate_latest_for_slot(expected_iso: str):
    """
    Success if latest.json contains an entry with draw_id == expected_iso
    and status == 'final' AND all picks have correct digit counts.
    """
    path, data = read_latest()
    if isinstance(data, str):
        return False, f"latest.json @ {path}: {data}"
    if not (isinstance(data, list) and data):
        return False, f"latest.json missing or empty @ {path}"
    # Find entry for this draw_id
    entry = next((e for e in data if isinstance(e, dict) and e.get("draw_id") == expected_iso), None)
    if not entry:
        return False, f"no entry for draw_id={expected_iso}"
    if entry.get("status") != "final":
        return False, f"entry not final (status={entry.get('status')})"
    ok = (
        is_final_digits(entry.get("pick2",""), 2) and
        is_final_digits(entry.get("pick3",""), 3) and
        is_final_digits(entry.get("pick4",""), 4) and
        is_final_digits(entry.get("pick5",""), 5)
    )
    if not ok:
        return False, "picks incomplete or wrong length"
    return True, f"OK • picks={entry.get('pick2')} {entry.get('pick3')} {entry.get('pick4')} {entry.get('pick5')}"

def run_ocr_once(expected_iso: str):
    """
    Run the OCR child once and validate latest.json for this slot.
    Returns (ok: bool, note: str, exit_code: int)
    """
    cmd = [sys.executable, str(BOT), "--now"]
    log(f"Running OCR: {' '.join(cmd)} (cwd={BOT.parent})")
    exitcode = -999
    try:
        p = subprocess.Popen(
            cmd, cwd=str(BOT.parent),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1
        )
        # stream to log
        for line in p.stdout:
            line = (line or "").rstrip("\r\n")
            if line: log(f"OCR> {line}")
        p.wait(timeout=240)
        exitcode = p.returncode
        log(f"OCR exit={exitcode}")
    except Exception as e:
        return False, f"start/run error: {e}", exitcode

    ok, note = validate_latest_for_slot(expected_iso)
    return ok, note, exitcode

def try_with_retries():
    """
    Attempt sequence: T0, then +12s, then +5s.
    Stop early on success. Log final FAIL if all three fail.
    """
    now = datetime.now(TZ)
    expected_iso = expected_draw_dt(now).isoformat()
    delays = [0, 12, 5]  # seconds between attempts (initial has 0 delay)

    last_note = ""
    last_exit = None

    for attempt, delay in enumerate(delays, start=1):
        if delay > 0:
            log(f"Retry policy: sleeping {delay}s before attempt {attempt}")
            time.sleep(delay)
        log(f"Attempt {attempt}/3 for draw_id={expected_iso}")
        ok, note, exitcode = run_ocr_once(expected_iso)
        last_note, last_exit = note, exitcode
        if ok:
            log(f"SUCCESS draw_id={expected_iso} • {note}")
            return
        else:
            log(f"Attempt {attempt} FAILED • {note} • exit={exitcode}")

    # All failed
    log(f"FAIL draw_id={expected_iso} after 3 attempts • last_note='{last_note}' • last_exit={last_exit}")

def main():
    if "--now" in sys.argv:
        try_with_retries(); return
    if "--debug" in sys.argv:
        now = datetime.now(TZ)
        upcoming = [t for t in (day_slots(now.date()) + day_slots((now+timedelta(days=1)).date())) if t > now][:8]
        for t in upcoming:
            print("DEBUG next slot:", t.strftime("%Y-%m-%d %H:%M:%S %Z"))
        return

    log(f"Scheduler up (:11:00, :41:00) • BOT={BOT}")
    while True:
        now = datetime.now(TZ)
        run_at = next_run(now)
        secs = max(0, int((run_at - now).total_seconds()))
        log(f"Next run at {run_at.strftime('%Y-%m-%d %H:%M:%S %Z')} (in {secs}s)")
        while datetime.now(TZ) < run_at:
            time.sleep(SLEEP)
        try_with_retries()

if __name__ == "__main__":
    main()
