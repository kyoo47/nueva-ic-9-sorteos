#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os, re, json, sys, time as _t
from pathlib import Path
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

import cv2, pytesseract
import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

# ======= Constantes =======
TZ = ZoneInfo("America/New_York")
PAGE_URL = "http://instantcash.gaminglts.com:82/"
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

BASE = Path(__file__).resolve().parent
CONFIG_PATH = (BASE / "config.json").resolve()
LATEST_JSON = (BASE / "latest.json").resolve()

PICKS = ["pick2", "pick3", "pick4", "pick5"]
EXPECTED = {"pick2":2, "pick3":3, "pick4":4, "pick5":5}

DEBUG = False  # True para volcar crops en ./debug

# ======= Carga config =======
def load_cfg():
    with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:  # BOM-safe
        return json.load(f)

# ======= Screenshot: viewport-only, DPR=1, zoom 100% =======
def _ensure_stable_viewport(page, width, height, target_dpr=1.0, max_wait_ms=1500):
    deadline = _t.time() + max_wait_ms/1000.0
    reapplied = False
    while _t.time() < deadline:
        iw, ih, dpr = page.evaluate("[innerWidth, innerHeight, devicePixelRatio]")
        if iw==width and ih==height and abs(dpr-target_dpr)<0.01:
            return
        if not reapplied:
            page.set_viewport_size({"width": width, "height": height})
            page.evaluate("document.body.style.zoom='100%'")
            reapplied = True
        page.wait_for_timeout(80)

def screenshot_page(path, settle_ms=300):
    cfg = load_cfg()
    vp = cfg.get("viewport", {})
    width  = int(vp.get("width", 1366))
    height = int(vp.get("height", 768))

    with sync_playwright() as p:
        # Edge si está, si no Chromium
        try:
            browser = p.chromium.launch(
                channel="msedge", headless=False,
                args=[f"--window-size={width},{height}","--high-dpi-support=1","--force-device-scale-factor=1"]
            )
        except Exception:
            browser = p.chromium.launch(
                headless=False,
                args=[f"--window-size={width},{height}","--high-dpi-support=1","--force-device-scale-factor=1"]
            )

        ctx = browser.new_context(
            viewport={"width":width,"height":height},
            device_scale_factor=1,  # DPR=1
            screen={"width":width,"height":height},
            timezone_id="America/New_York",
            locale="en-US",
            ignore_https_errors=True,
        )
        page = ctx.new_page()
        page.add_style_tag(content="html,body{margin:0!important}*{animation:none!important;transition:none!important}")
        page.goto(PAGE_URL, wait_until="domcontentloaded", timeout=60000)
        _ensure_stable_viewport(page, width, height)
        page.evaluate("window.scrollTo(0,0)")
        page.evaluate("document.body.style.zoom='100%'")
        page.wait_for_load_state("networkidle")
        if settle_ms>0: page.wait_for_timeout(settle_ms)
        # CLAVE: solo viewport
        page.screenshot(path=path, full_page=False)
        browser.close()

# ======= OCR helpers (tu lógica Pro) =======
def crop_with_pad(pil_img, roi, pad=8):
    x,y,w,h = roi
    x0=max(0,x-pad); y0=max(0,y-pad); x1=x+w+pad; y1=y+h+pad
    return pil_img.crop((x0,y0,x1,y1))

def upscale(pil_img, scale=3):
    arr = np.array(pil_img)
    up = cv2.resize(arr, (0,0), fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return up  # RGB np.array

def yellow_mask(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    lower = np.array([15, 90,120], np.uint8)
    upper = np.array([40,255,255], np.uint8)
    m = cv2.inRange(hsv, lower, upper)
    k = np.ones((5,5), np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k, iterations=2)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN , k, iterations=1)
    return m

def white_mask(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, np.array([0,0,200],np.uint8), np.array([180,80,255],np.uint8))

def order_row_major(boxes):
    if not boxes: return []
    by_y = sorted(boxes, key=lambda b:b[1])
    avg_h = sum(b[3] for b in by_y)/len(by_y)
    row_thr = max(6, avg_h*0.6)
    rows=[]; cur=[by_y[0]]
    for b in by_y[1:]:
        if abs(b[1]-cur[-1][1]) <= row_thr: cur.append(b)
        else: rows.append(sorted(cur, key=lambda r:r[0])); cur=[b]
    rows.append(sorted(cur, key=lambda r:r[0]))
    return [b for row in rows for b in row]

def pick_digit_boxes(mask, want_n):
    cnts,_ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes=[]
    for c in cnts:
        x,y,w,h = cv2.boundingRect(c)
        area = cv2.contourArea(c)
        if w<14 or h<14 or area<120: continue
        per = cv2.arcLength(c, True) + 1e-6
        circ = 4*np.pi*area/(per*per)
        if circ < 0.55: continue
        boxes.append((x,y,w,h))
    if not boxes: return []
    return order_row_major(boxes)[:want_n]

def ocr_single_digit(img_bin):
    txt = pytesseract.image_to_string(
        Image.fromarray(img_bin),
        config="-c tessedit_char_whitelist=0123456789 --psm 10"
    )
    m = re.search(r"\d", txt or "")
    return m.group(0) if m else ""

def read_row_rgb(row_rgb, want_n, label):
    up_rgb = upscale(row_rgb, scale=3)                # RGB
    up_bgr = cv2.cvtColor(up_rgb, cv2.COLOR_RGB2BGR)  # BGR
    ymask  = yellow_mask(up_bgr)
    boxes  = pick_digit_boxes(ymask, want_n)

    digits=[]
    if DEBUG:
        os.makedirs("debug", exist_ok=True)
        dbg = up_bgr.copy()
        for (x,y,w,h) in boxes:
            cv2.rectangle(dbg,(x,y),(x+w,y+h),(0,255,0),2)
        cv2.imwrite(f"debug/{label}_balls.png", dbg)
        cv2.imwrite(f"debug/{label}_ymask.png", ymask)

    for i,(x,y,w,h) in enumerate(boxes):
        xi = x + int(w*0.18); yi = y + int(h*0.18)
        wi = max(1,int(w*0.64)); hi = max(1,int(h*0.64))
        ball = up_bgr[yi:yi+hi, xi:xi+wi]
        wmask = white_mask(ball)
        gray  = cv2.cvtColor(ball, cv2.COLOR_BGR2GRAY)
        glyph = cv2.bitwise_and(gray, gray, mask=wmask)
        _, bin_img = cv2.threshold(glyph, 0, 255, cv2.THRESH_BINARY+cv2.THRESH_OTSU)
        bin_img = cv2.bitwise_not(bin_img)
        if DEBUG: cv2.imwrite(f"debug/{label}_digit{i+1}.png", bin_img)
        d = ocr_single_digit(bin_img)
        digits.append(d if d else "?")

    return "".join(digits)

def detect_from_roi(base_pil, roi, want_n, label):
    row = crop_with_pad(base_pil, roi, pad=8)
    return read_row_rgb(np.array(row), want_n, label)

# ======= latest.json manejo robusto =======
def load_previous_result():
    try:
        if LATEST_JSON.exists():
            data = json.loads(LATEST_JSON.read_text(encoding="utf-8"))
            if isinstance(data, dict): data=[data]
            if not isinstance(data, list): return []
            best={}
            for e in data:
                k=e.get("draw_id","")
                if not k: continue
                cur=best.get(k)
                if cur is None: best[k]=e
                else:
                    cur_fin = cur.get("status")=="final"
                    e_fin   = e.get("status")  =="final"
                    if (not cur_fin and e_fin) or (e.get("captured_at","")>cur.get("captured_at","")):
                        best[k]=e
            return sorted(best.values(), key=lambda x:x.get("draw_id",""))
    except: pass
    return []

def compute_draw_time_et():
    now = datetime.now(TZ)
    if now.hour < 10: return datetime.combine(now.date(), dtime(10,0), TZ)
    minute_slot = 0 if now.minute<30 else 30
    dt = now.replace(minute=minute_slot, second=0, microsecond=0)
    if dt.hour < 10: dt = dt.replace(hour=10, minute=0)
    if dt.hour > 22 or (dt.hour==22 and dt.minute>0): dt = dt.replace(hour=22, minute=0)
    return dt

def is_final(res):
    for k,n in EXPECTED.items():
        if len(re.sub(r"\D","", res.get(k,"") or "")) != n:
            return False
    return True

def write_latest_json(results, status):
    BASE.mkdir(parents=True, exist_ok=True)
    draw_time = compute_draw_time_et()
    draw_id = draw_time.isoformat()
    prev = load_previous_result()
    # evita escribir si es igual al ya guardado para ese draw
    if prev:
        for e in prev:
            if e.get("draw_id")==draw_id:
                if all((e.get(k,"") or "")==(results.get(k,"") or "") for k in PICKS) and e.get("status")==status:
                    return False, draw_id
                break

    payload = {
        "draw_id": draw_id,
        "captured_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "status": status,
        "pick2": results.get("pick2",""),
        "pick3": results.get("pick3",""),
        "pick4": results.get("pick4",""),
        "pick5": results.get("pick5",""),
    }
    new_data = [e for e in prev if e.get("draw_id")!=draw_id] + [payload]
    new_data.sort(key=lambda x: x.get("draw_id",""))

    tmp = str(LATEST_JSON)+".tmp"
    try: os.remove(tmp)
    except: pass

    with open(tmp,"w",encoding="utf-8") as f:
        json.dump(new_data, f, ensure_ascii=False, indent=2)

    last_err=None
    for _ in range(12):  # ~6s
        try:
            os.replace(tmp, LATEST_JSON)
            return True, draw_id
        except PermissionError as e:
            last_err=e; _t.sleep(0.5)
    try: os.replace(tmp, str(LATEST_JSON)+".next")
    except: pass
    raise last_err

# ======= Detección completa =======
def detect_all(base_img, cfg):
    rois = cfg.get("roi", {})
    out={}
    for label in PICKS:
        roi = rois.get(label)
        out[label] = detect_from_roi(base_img, roi, EXPECTED[label], label) if roi else ""
    return out

# ======= Main =======
def main():
    # Soporta --now para scheduler2
    screenshot_page("page.png", settle_ms=300)
    base = Image.open("page.png").convert("RGB")
    cfg  = load_cfg()
    results = detect_all(base, cfg)

    for k in PICKS:
        print(f"{k}: {results.get(k,'')}")
    if not is_final(results):
        print("OCR incomplete -> not saving latest.json this run")
        return

    was_updated, _ = write_latest_json(results, "final")
    draw_time = compute_draw_time_et()
    print(f"Draw: {draw_time.strftime('%Y-%m-%d %H:%M')} Numbers: {' '.join(results[k] for k in PICKS)}")
    print("latest.json updated" if was_updated else "same result for this draw time - no update")

if __name__ == "__main__":
    # Permite invocación directa o con --now
    main()
