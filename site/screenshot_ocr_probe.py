import os, re, json, time
from datetime import datetime
import cv2, pytesseract
from PIL import Image
import numpy as np
from playwright.sync_api import sync_playwright

# explicit path (safe even if PATH already set)
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

HERE = os.path.dirname(__file__)
CONFIG_PATH = os.path.join(HERE, "config.json")
PAGE_URL = "http://instantcash.gaminglts.com:82/"
PICKS = ["pick2", "pick3", "pick4", "pick5"]
EXPECTED = {"pick2": 2, "pick3": 3, "pick4": 4, "pick5": 5}

def load_cfg():
    with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:  # BOM-safe
        return json.load(f)

def screenshot_page(path, settle_ms=0, wait_mode="networkidle"):
    cfg = load_cfg()
    vp = cfg.get("viewport", {})
    width  = int(vp.get("width", 1366))
    height = int(vp.get("height", 768))

    with sync_playwright() as p:
        # Prefer Edge on Windows; fall back to bundled Chromium if not installed
        try:
            browser = p.chromium.launch(
                channel="msedge",
                headless=False,
                args=[
                    f"--window-size={width},{height}",
                    "--high-dpi-support=1",
                    "--force-device-scale-factor=1",
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                ],
            )
        except Exception:
            browser = p.chromium.launch(
                headless=False,
                args=[
                    f"--window-size={width},{height}",
                    "--high-dpi-support=1",
                    "--force-device-scale-factor=1",
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                ],
            )

        context = browser.new_context(
            viewport={"width": width, "height": height},
            device_scale_factor=1,                      # lock DPR=1
            screen={"width": width, "height": height},
            timezone_id="America/New_York",
            locale="en-US",
            ignore_https_errors=True,
        )
        page = context.new_page()

        # Stop layout shifts from CSS animations/transitions
        page.add_style_tag(content="""
            html,body{margin:0!important;padding:0!important;overflow:auto!important}
            *{animation:none!important;transition:none!important}
        """)

        page.goto(PAGE_URL, wait_until=wait_mode, timeout=60000)

        # Re-assert viewport & zoom after navigation
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("document.body.style.zoom='100%'")

        _ensure_stable_viewport(page, width, height, target_dpr=1, max_wait_ms=2000)

        if settle_ms > 0:
            page.wait_for_timeout(settle_ms)

        page.evaluate("window.scrollTo(0,0)")
        page.screenshot(path=path, full_page=True)
        browser.close()

def _ensure_stable_viewport(page, width, height, target_dpr=1, max_wait_ms=1500):
    import time as _t
    deadline = _t.time() + (max_wait_ms/1000.0)
    reapplied = False
    while _t.time() < deadline:
        iw, ih, dpr = page.evaluate("[window.innerWidth, window.innerHeight, window.devicePixelRatio]")
        if iw == width and ih == height and abs(dpr - target_dpr) < 0.01:
            return
        if not reapplied:
            page.set_viewport_size({"width": width, "height": height})
            page.evaluate("document.body.style.zoom='100%'")
            reapplied = True
        page.wait_for_timeout(100)

def crop_with_pad(pil_img, roi, pad=8):
    x, y, w, h = roi
    x0 = max(0, x - pad); y0 = max(0, y - pad)
    x1 = x + w + pad;     y1 = y + h + pad
    return pil_img.crop((x0, y0, x1, y1))

def upscale(pil_img, scale=3):
    arr = np.array(pil_img)
    up = cv2.resize(arr, (0,0), fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return up  # numpy RGB

def yellow_mask(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    lower = np.array([15, 90, 120], np.uint8)
    upper = np.array([40, 255, 255], np.uint8)
    mask = cv2.inRange(hsv, lower, upper)
    kernel = np.ones((5,5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN,  kernel, iterations=1)
    return mask

def white_mask(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    lower = np.array([0, 0, 200], np.uint8)
    upper = np.array([180, 80, 255], np.uint8)
    return cv2.inRange(hsv, lower, upper)

def order_row_major(boxes):
    if not boxes: return []
    boxes_y = sorted(boxes, key=lambda b: b[1])
    avg_h = sum(b[3] for b in boxes_y) / len(boxes_y)
    row_thresh = max(6, avg_h * 0.6)
    rows, current = [], [boxes_y[0]]
    for b in boxes_y[1:]:
        if abs(b[1] - current[-1][1]) <= row_thresh:
            current.append(b)
        else:
            rows.append(sorted(current, key=lambda r: r[0]))
            current = [b]
    rows.append(sorted(current, key=lambda r: r[0]))
    return [b for row in rows for b in row]

def pick_digit_boxes(mask, want_n):
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in cnts:
        x,y,w,h = cv2.boundingRect(c)
        area = cv2.contourArea(c)
        if w < 14 or h < 14 or area < 120:  # noise
            continue
        per = cv2.arcLength(c, True) + 1e-6
        circ = 4*np.pi*area/(per*per)
        if circ < 0.55:
            continue
        boxes.append((x,y,w,h))
    if not boxes: return []
    ordered = order_row_major(boxes)
    return ordered[:want_n]

def ocr_single_digit(img_bin):
    pil = Image.fromarray(img_bin)
    txt = pytesseract.image_to_string(
        pil, config=r'-c tessedit_char_whitelist=0123456789 --psm 10'
    )
    m = re.search(r"\d", txt or "")
    return m.group(0) if m else ""

def run_once(outdir, tag):
    # load page
    page_path = os.path.join(outdir, f"page_{tag}.png")
    # try two modes: networkidle + domcontentloaded settle
    # here we already passed settle before calling this; this function just parses
    base = Image.open(page_path).convert("RGB")
    cfg = load_cfg(); rois = cfg.get("roi", {})
    results = {}

    for label in PICKS:
        roi = rois.get(label)
        if not roi:
            results[label] = ""
            continue
        want_n = EXPECTED[label]

        row = crop_with_pad(base, roi, pad=8)
        up_rgb = upscale(row, scale=3)
        up_bgr = cv2.cvtColor(up_rgb, cv2.COLOR_RGB2BGR)

        ymask = yellow_mask(up_bgr)
        boxes = pick_digit_boxes(ymask, want_n)

        dbg = up_bgr.copy()
        for (x,y,w,h) in boxes:
            cv2.rectangle(dbg, (x,y), (x+w,y+h), (0,255,0), 2)
        cv2.imwrite(os.path.join(outdir, f"{tag}_{label}_balls.png"), dbg)
        cv2.imwrite(os.path.join(outdir, f"{tag}_{label}_ymask.png"), ymask)

        digits = []
        for i,(x,y,w,h) in enumerate(boxes):
            xi = x + int(w*0.18); yi = y + int(h*0.18)
            wi = max(1, int(w*0.64)); hi = max(1, int(h*0.64))
            ball = up_bgr[yi:yi+hi, xi:xi+wi]

            wmask = white_mask(ball)
            gray  = cv2.cvtColor(ball, cv2.COLOR_BGR2GRAY)
            glyph = cv2.bitwise_and(gray, gray, mask=wmask)
            _, bin_img = cv2.threshold(glyph, 0, 255, cv2.THRESH_BINARY+cv2.THRESH_OTSU)
            bin_img = cv2.bitwise_not(bin_img)

            cv2.imwrite(os.path.join(outdir, f"{tag}_{label}_digit{i+1}.png"), bin_img)
            d = ocr_single_digit(bin_img)
            digits.append(d if d else "?")

        results[label] = "".join(digits)

    print(f"[{tag}] " + "  ".join(f"{k}:{results[k]}" for k in PICKS))
    return results

def main():
    run_id = datetime.now().strftime("run-%Y%m%d-%H%M%S")
    os.makedirs(run_id, exist_ok=True)

    # Shot A: immediate after networkidle
    shotA = os.path.join(run_id, "page_A.png")
    screenshot_page(shotA, settle_ms=0, wait_mode="networkidle")

    # Shot B: wait extra 3000 ms (3 sec) after load
    shotB = os.path.join(run_id, "page_B.png")
    screenshot_page(shotB, settle_ms=3000, wait_mode="networkidle")

    # Parse both
    run_once(run_id, "A")
    run_once(run_id, "B")

if __name__ == "__main__":
    main()
