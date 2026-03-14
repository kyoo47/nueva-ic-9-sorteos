# instacash_fsm.py — OBS 28+ / Python 3.11 x64
# Schedule: 10:00–22:00 ET. Triggers every hh:05 and hh:35.
# Flow: main → [5s] ic animation → animation (verifica 'pageurl' bajo overlay)
# → ocultar 'ic videos' sólo cuando pasa la verificación → [5m50s] seguir en animation
# → [40s] ic animation → main. El gating usa SOLO 'pageurl' con chequeo de 4 esquinas.

import obspython as obs
from datetime import datetime, timedelta, time
import uuid, os, sys, json, time as _time
from pathlib import Path

# ---------------- Optional deps (requeridos para verificar) ----------------
try:
    from PIL import Image
    PIL_OK = True
except Exception:
    PIL_OK = False

try:
    from websocket import create_connection
    WSCLIENT_OK = True
except Exception:
    WSCLIENT_OK = False

# ---------------- Names ----------------
SCENE_MAIN_NAME        = "main"
SCENE_IC_ANIM_NAME     = "ic animation"
SCENE_ANIMATION_NAME   = "animation"

SRC_MAIN_BROWSER       = "instancashpage"   # en 'main'
SRC_ICANIM_VIDEO       = "ic video"         # en 'ic animation'
SRC_ANIM_IC_VIDEO      = "ic videos"        # overlay en 'animation'
SRC_ANIM_PAGE_URL      = "pageurl"          # Browser Source en 'animation'

# ---------------- Timings ----------------
IC_BUMPER_SEC          = 5                  # antes de entrar a 'animation'
END_BUMPER_SEC         = 40                 # antes de volver a main
ANIMATION_HOLD_SEC     = 5*60 + 50          # tiempo en 'animation'

ACTIVE_START_ET        = time(10, 0, 0)     # 10:00
ACTIVE_END_ET          = time(22, 0, 0)     # 22:00
TRIGGER_MINUTES        = (5, 35)            # :05 y :35

# ---------------- Visual gate (4 esquinas negras en 'pageurl') ----------------
CORNER_SIZE_PX         = 96                 # tamaño del cuadro por esquina
CORNER_INSET_PX        = 24                 # separación desde cada borde
LUMA_MAX_BLACK         = 10                 # 0..255; píxel negro si luma <= 10
CORNER_MIN_BLACK_PCT   = 0.98               # cada esquina debe ser >=98% negra
CONSECUTIVE_PASSES     = 1                  # confirmaciones consecutivas requeridas

# Ritmo de intentos/refresh
VERIFY_INTERVAL_MS     = 1200               # cadencia de verificación
REFRESH_GAP_MS         = 1200               # estabilización tras refresh
VERIFY_TIMEOUT_MS      = 90_000             # ventana máxima de verificación

# Guardia post-reveal
POST_GUARD_SEC         = 3.0                # vigilar tras revelar
POST_GUARD_INTERVAL_MS = 500

# ---------------- obs-websocket v5 ----------------
WS_HOST_DEFAULT        = "127.0.0.1"
WS_PORT_DEFAULT        = 4455
WS_PASSWORD_DEFAULT    = ""

# ---------------- TZ ----------------
try:
    from zoneinfo import ZoneInfo
    TZ_NY = ZoneInfo("America/New_York")
except Exception:
    TZ_NY = None

def now_et():
    n = datetime.now()
    return datetime.now(TZ_NY) if TZ_NY else n

# ---------------- Log ----------------
def log(msg):  obs.script_log(obs.LOG_INFO,    f"[instacash] {msg}")
def warn(msg): obs.script_log(obs.LOG_WARNING, f"[instacash] {msg}")
def err(msg):  obs.script_log(obs.LOG_ERROR,   f"[instacash] {msg}")

# ---------------- OBS utils ----------------
def get_scene(name):
    return obs.obs_get_source_by_name(name)

def switch_to_scene(name):
    src = get_scene(name)
    if not src:
        err(f"Scene NOT FOUND: {name}")
        return False
    try:
        obs.obs_frontend_set_current_scene(src)
        log(f"Switched to: {name}")
        return True
    finally:
        obs.obs_source_release(src)

def set_visible(scene_name, source_name, visible):
    sc = get_scene(scene_name)
    if not sc:
        err(f"Scene NOT FOUND: {scene_name}")
        return False
    try:
        scene = obs.obs_scene_from_source(sc)
        if not scene:
            err(f"Invalid scene: {scene_name}")
            return False
        item = obs.obs_scene_find_source(scene, source_name)
        if not item:
            err(f"Source '{source_name}' NOT in scene '{scene_name}'")
            return False
        obs.obs_sceneitem_set_visible(item, visible)
        return True
    finally:
        obs.obs_source_release(sc)

def browser_refresh_or_bust(source_name):
    """Acción nativa refresh; fallback cache-buster."""
    src = obs.obs_get_source_by_name(source_name)
    if not src:
        err(f"Browser NOT FOUND: {source_name}")
        return False
    try:
        try:
            a = obs.obs_data_create()
            obs.obs_data_set_string(a, "action", "refresh")
            obs.obs_source_send_action(src, a)
            obs.obs_data_release(a)
            log(f"Refresh action → {source_name}")
            return True
        except Exception:
            pass
        s = obs.obs_source_get_settings(src)
        url = obs.obs_data_get_string(s, "url")
        if not url:
            obs.obs_data_release(s)
            err(f"Browser '{source_name}' URL empty")
            return False
        base = url.split("cb_instacash=")[0].rstrip("?&")
        sep = "&" if "?" in base else "?"
        new_url = f"{base}{sep}cb_instacash={uuid.uuid4().hex}"
        obs.obs_data_set_string(s, "url", new_url)
        obs.obs_source_update(src, s)
        obs.obs_data_release(s)
        log(f"Cache-bust → {source_name}")
        return True
    finally:
        obs.obs_source_release(src)

# ---------------- One-shot helper ----------------
def after(delay_ms, cb):
    def wrapper():
        try: obs.timer_remove(wrapper)
        except: pass
        try: cb()
        except Exception as e: err(f"Callback error: {e}")
    obs.timer_add(wrapper, max(0, int(delay_ms)))
    return wrapper

# ---------------- Validation ----------------
def validate_setup():
    ok = True
    for s in (SCENE_MAIN_NAME, SCENE_IC_ANIM_NAME, SCENE_ANIMATION_NAME):
        if not get_scene(s): err(f"Missing scene: {s}"); ok = False
    checks = [
        (SCENE_MAIN_NAME,      SRC_MAIN_BROWSER),
        (SCENE_IC_ANIM_NAME,   SRC_ICANIM_VIDEO),
        (SCENE_ANIMATION_NAME, SRC_ANIM_IC_VIDEO),
        (SCENE_ANIMATION_NAME, SRC_ANIM_PAGE_URL),
    ]
    for scn, srcn in checks:
        sc = get_scene(scn)
        if not sc: ok = False; continue
        try:
            scene = obs.obs_scene_from_source(sc)
            if not obs.obs_scene_find_source(scene, srcn):
                err(f"Missing source '{srcn}' in scene '{scn}'"); ok = False
        finally:
            obs.obs_source_release(sc)
    log("Validation OK" if ok else "Validation FAILED")
    return ok

# ---------------- Scheduling ----------------
def within_window(t):
    tt = t.timetz()
    return tt >= ACTIVE_START_ET.replace(tzinfo=t.tzinfo) and tt <= ACTIVE_END_ET.replace(tzinfo=t.tzinfo)

def compute_next_trigger(after_t):
    base = after_t.replace(second=0, microsecond=0)
    day = base.date()
    for dd in (0, 1):
        d = day + timedelta(days=dd)
        for h in range(ACTIVE_START_ET.hour, ACTIVE_END_ET.hour + 1):
            for m in TRIGGER_MINUTES:
                cand = datetime(d.year, d.month, d.day, h, m, 0, tzinfo=after_t.tzinfo)
                if cand >= after_t and within_window(cand):
                    return cand
    d = day + timedelta(days=1)
    return datetime(d.year, d.month, d.day, 10, 5, 0, tzinfo=after_t.tzinfo)

def schedule_next():
    t = now_et()
    nxt = compute_next_trigger(t)
    ms = max(0, int((nxt - t).total_seconds() * 1000))
    log(f"Next trigger {nxt.strftime('%H:%M:%S')} ET in {ms} ms")
    after(ms, lambda n=nxt: run_cycle(n))

# ---------------- obs-websocket minimal client ----------------
class OBSWS:
    def __init__(self, host, port, password, timeout=5.0):
        self.url = f"ws://{host}:{int(port)}"
        self.password = password or ""
        self.timeout = timeout
        self.ws = None
        self.connected = False

    @staticmethod
    def _b64_sha256(s: bytes) -> str:
        import base64, hashlib
        return base64.b64encode(hashlib.sha256(s).digest()).decode()

    def _recv_json(self, timeout=None):
        if not self.ws: return None
        self.ws.settimeout(timeout if timeout is not None else self.timeout)
        raw = self.ws.recv()
        return json.loads(raw)

    def _send_json(self, obj): self.ws.send(json.dumps(obj))

    def connect(self):
        self.ws = create_connection(self.url, timeout=self.timeout)
        hello = self._recv_json()
        if not hello or hello.get("op") != 0:
            raise RuntimeError("Invalid Hello")
        d = hello.get("d", {})
        auth = d.get("authentication")

        ident = {"op": 1, "d": {"rpcVersion": 1}}
        if auth:
            if not self.password:
                raise RuntimeError("Password required")
            challenge = auth.get("challenge", "")
            salt = auth.get("salt", "")
            secret = self._b64_sha256((self.password + salt).encode("utf-8"))
            authresp = self._b64_sha256((secret + challenge).encode("utf-8"))
            ident["d"]["authentication"] = authresp

        self._send_json(ident)
        end = _time.time() + self.timeout
        while _time.time() < end:
            msg = self._recv_json(timeout=max(0.1, end - _time.time()))
            if msg and msg.get("op") == 2:
                self.connected = True
                return True
        raise RuntimeError("Identify failed")

    def close(self):
        try:
            if self.ws: self.ws.close()
        finally:
            self.ws = None
            self.connected = False

    def request(self, request_type: str, request_data: dict, timeout=None):
        if not self.connected: raise RuntimeError("Not identified")
        req_id = str(uuid.uuid4())
        self._send_json({"op": 6, "d": {"requestType": request_type,
                                         "requestId": req_id,
                                         "requestData": request_data or {}}})
        end = _time.time() + (timeout or self.timeout)
        while _time.time() < end:
            msg = self._recv_json(timeout=max(0.1, end - _time.time()))
            if msg and msg.get("op") == 7 and msg["d"].get("requestId") == req_id:
                return msg["d"]
        raise RuntimeError(f"Request timeout: {request_type}")

    def save_source_screenshot(self, source_name: str, dest_path: str) -> bool:
        data = {"sourceName": source_name, "imageFormat": "png", "imageFilePath": dest_path}
        r = self.request("SaveSourceScreenshot", data)
        return bool(r.get("requestStatus", {}).get("result", False))

# ---------------- Global state ----------------
G_WS_HOST = WS_HOST_DEFAULT
G_WS_PORT = WS_PORT_DEFAULT
G_WS_PASSWORD = WS_PASSWORD_DEFAULT
G_WS = None

G_VERIFY_ACTIVE = False
G_VERIFY_DEADLINE = 0
G_VERIFY_ATTEMPTS = 0
G_VERIFY_CONSEC = 0

G_POST_GUARD_ACTIVE = False
G_POST_GUARD_UNTIL = 0

# ---------------- Helpers ----------------
def _tmp_png_path():
    base = Path(os.environ.get("TEMP", str(Path.home()))) / "instacash_fsm"
    base.mkdir(parents=True, exist_ok=True)
    return (base / f"shot_{uuid.uuid4().hex}.png").as_posix()

def _ensure_ws():
    global G_WS
    if not WSCLIENT_OK:
        warn("websocket-client not installed. Verification disabled.")
        return False
    if G_WS and G_WS.connected:
        return True
    try:
        G_WS = OBSWS(G_WS_HOST, G_WS_PORT, G_WS_PASSWORD)
        G_WS.connect()
        log(f"obs-websocket connected ws://{G_WS_HOST}:{G_WS_PORT}")
        return True
    except Exception as e:
        warn(f"obs-websocket connect failed: {e}")
        G_WS = None
        return False

# ---------------- Blackness analysis: 4 esquinas ----------------
def _pct_black(gray_region):
    hist = gray_region.histogram()  # 256 bins
    under = sum(hist[:LUMA_MAX_BLACK + 1])
    w, h = gray_region.size
    return under / max(1, (w * h))

def _corner_boxes(w, h, size_px, inset_px):
    size = max(8, min(size_px, w // 3, h // 3))
    inset = max(0, min(inset_px, w // 4, h // 4))
    # TL, TR, BL, BR
    tl = (inset, inset, inset + size, inset + size)
    tr = (w - inset - size, inset, w - inset, inset + size)
    bl = (inset, h - inset - size, inset + size, h - inset)
    br = (w - inset - size, h - inset - size, w - inset, h - inset)
    # Clamp to image
    def clamp(b):
        l, t, r, btm = b
        l = max(0, min(l, w-1)); r = max(l+1, min(r, w))
        t = max(0, min(t, h-1)); btm = max(t+1, min(btm, h))
        return (l, t, r, btm)
    return {"TL": clamp(tl), "TR": clamp(tr), "BL": clamp(bl), "BR": clamp(br)}

def _corners_black_enough(png_path):
    """Devuelve (passed, dict porcentajes por esquina)."""
    if not PIL_OK:
        return False, {}
    im = Image.open(png_path).convert("L")
    w, h = im.size
    boxes = _corner_boxes(w, h, CORNER_SIZE_PX, CORNER_INSET_PX)
    pct = {}
    passed = True
    for name, box in boxes.items():
        region = im.crop(box)
        p = _pct_black(region)
        pct[name] = p
        if p < CORNER_MIN_BLACK_PCT:
            passed = False
    return passed, pct

# ---------------- Verify loop ----------------
def start_verify_loop():
    global G_VERIFY_ACTIVE, G_VERIFY_DEADLINE, G_VERIFY_ATTEMPTS, G_VERIFY_CONSEC
    G_VERIFY_ACTIVE = True
    G_VERIFY_CONSEC = 0
    G_VERIFY_ATTEMPTS = 0
    G_VERIFY_DEADLINE = int(_time.time() * 1000) + VERIFY_TIMEOUT_MS

    set_visible(SCENE_ANIMATION_NAME, SRC_ANIM_PAGE_URL, True)
    set_visible(SCENE_ANIMATION_NAME, SRC_ANIM_IC_VIDEO, True)
    after(0, verify_attempt_refresh)

def stop_verify_loop():
    global G_VERIFY_ACTIVE
    G_VERIFY_ACTIVE = False

def verify_attempt_refresh():
    if not G_VERIFY_ACTIVE:
        return
    now_ms = int(_time.time() * 1000)
    if now_ms > G_VERIFY_DEADLINE:
        warn("Verify timeout. Keeping overlay visible for this block.")
        stop_verify_loop()
        return
    browser_refresh_or_bust(SRC_ANIM_PAGE_URL)
    after(REFRESH_GAP_MS, verify_attempt_shoot)

def verify_attempt_shoot():
    if not G_VERIFY_ACTIVE:
        return
    if not _ensure_ws():
        after(VERIFY_INTERVAL_MS, verify_attempt_refresh)
        return

    png = _tmp_png_path()
    ok = False
    try:
        ok = G_WS.save_source_screenshot(SRC_ANIM_PAGE_URL, png)
    except Exception as e:
        warn(f"SaveSourceScreenshot failed: {e}")
        ok = False

    if not ok:
        try: os.path.exists(png) and os.remove(png)
        except: pass
        after(VERIFY_INTERVAL_MS, verify_attempt_refresh)
        return

    passed, pct = _corners_black_enough(png)
    try: os.remove(png)
    except: pass

    attempt = _inc_attempt()
    pct_str = " ".join([f"{k}:{int(v*100)}%" for k,v in pct.items()]) if pct else "n/a"
    if passed:
        global G_VERIFY_CONSEC
        G_VERIFY_CONSEC += 1
        log(f"Verify #{attempt}: corners OK ({pct_str}) [{G_VERIFY_CONSEC}/{CONSECUTIVE_PASSES}]")
        if G_VERIFY_CONSEC >= CONSECUTIVE_PASSES:
            set_visible(SCENE_ANIMATION_NAME, SRC_ANIM_IC_VIDEO, False)
            stop_verify_loop()
            start_post_guard()
        else:
            after(VERIFY_INTERVAL_MS, verify_attempt_refresh)
    else:
        G_VERIFY_CONSEC = 0
        log(f"Verify #{attempt}: corners NOT OK ({pct_str}) → retry")
        after(VERIFY_INTERVAL_MS, verify_attempt_refresh)

def _inc_attempt():
    global G_VERIFY_ATTEMPTS
    G_VERIFY_ATTEMPTS += 1
    return G_VERIFY_ATTEMPTS

# ---------------- Post-reveal guard ----------------
def start_post_guard():
    global G_POST_GUARD_ACTIVE, G_POST_GUARD_UNTIL
    G_POST_GUARD_ACTIVE = True
    G_POST_GUARD_UNTIL = _time.time() + POST_GUARD_SEC
    after(POST_GUARD_INTERVAL_MS, post_guard_tick)

def stop_post_guard():
    global G_POST_GUARD_ACTIVE
    G_POST_GUARD_ACTIVE = False

def post_guard_tick():
    if not G_POST_GUARD_ACTIVE:
        return
    if _time.time() >= G_POST_GUARD_UNTIL:
        stop_post_guard()
        return
    if not _ensure_ws():
        after(POST_GUARD_INTERVAL_MS, post_guard_tick)
        return

    png = _tmp_png_path()
    ok = False
    try:
        ok = G_WS.save_source_screenshot(SRC_ANIM_PAGE_URL, png)
    except:
        ok = False

    if ok:
        passed, pct = _corners_black_enough(png)
    else:
        passed, pct = (False, {})
    try:
        if os.path.exists(png): os.remove(png)
    except: pass

    if not passed:
        set_visible(SCENE_ANIMATION_NAME, SRC_ANIM_IC_VIDEO, True)
        stop_post_guard()
        start_verify_loop()
        return

    after(POST_GUARD_INTERVAL_MS, post_guard_tick)

# ---------------- Cycle ----------------
def run_cycle(trigger_t):
    log(f"Cycle start @{trigger_t.strftime('%H:%M:%S')} ET")
    if not switch_to_scene(SCENE_IC_ANIM_NAME):
        schedule_next(); return
    after(IC_BUMPER_SEC * 1000, animation_phase)

def animation_phase():
    if not switch_to_scene(SCENE_ANIMATION_NAME):
        schedule_next(); return

    set_visible(SCENE_ANIMATION_NAME, SRC_ANIM_PAGE_URL, True)
    set_visible(SCENE_ANIMATION_NAME, SRC_ANIM_IC_VIDEO, True)

    start_verify_loop()
    after(ANIMATION_HOLD_SEC * 1000, post_animation_bumper)

def post_animation_bumper():
    stop_verify_loop()
    stop_post_guard()
    if not switch_to_scene(SCENE_IC_ANIM_NAME):
        schedule_next(); return
    after(END_BUMPER_SEC * 1000, back_to_main)

def back_to_main():
    switch_to_scene(SCENE_MAIN_NAME)
    schedule_next()

# ---------------- OBS hooks ----------------
def run_now_pressed(props, prop):
    after(1000, lambda: run_cycle(now_et()))
    return True

def script_description():
    return ("Instacash scheduler con compuerta de 4 esquinas negras sobre 'pageurl'. "
            "Si no pasan las esquinas, se mantiene el overlay; tras revelar hay guardia 3s.")

def script_load(settings):
    global G_WS_HOST, G_WS_PORT, G_WS_PASSWORD
    log("Loaded")

    G_WS_HOST = obs.obs_data_get_string(settings, "ws_host") or WS_HOST_DEFAULT
    G_WS_PORT = obs.obs_data_get_int(settings, "ws_port") or WS_PORT_DEFAULT
    G_WS_PASSWORD = obs.obs_data_get_string(settings, "ws_password") or WS_PASSWORD_DEFAULT

    if not validate_setup():
        err("Fix names/sources and Reload.")
        return

    if WSCLIENT_OK: _ensure_ws()
    else: warn("websocket-client not installed; verification disabled.")
    if not PIL_OK: warn("Pillow not installed; cannot analyze screenshots.")

    schedule_next()

def script_unload():
    global G_WS
    try:
        stop_verify_loop()
        stop_post_guard()
        if G_WS: G_WS.close()
    except Exception:
        pass
    log("Unloaded")

def script_update(settings):
    global G_WS_HOST, G_WS_PORT, G_WS_PASSWORD, G_WS
    host = obs.obs_data_get_string(settings, "ws_host") or WS_HOST_DEFAULT
    port = obs.obs_data_get_int(settings, "ws_port") or WS_PORT_DEFAULT
    pwd  = obs.obs_data_get_string(settings, "ws_password") or WS_PASSWORD_DEFAULT
    if (host, port, pwd) != (G_WS_HOST, G_WS_PORT, G_WS_PASSWORD):
        G_WS_HOST, G_WS_PORT, G_WS_PASSWORD = host, port, pwd
        if G_WS:
            try: G_WS.close()
            except: pass
        G_WS = None
        _ensure_ws()

def script_properties():
    props = obs.obs_properties_create()
    obs.obs_properties_add_button(props, "run_now", "Run test cycle in 1s", run_now_pressed)
    obs.obs_properties_add_text(props, "ws_host", "obs-websocket host", obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_int(props, "ws_port", "obs-websocket port", 1, 65535, 1)
    obs.obs_properties_add_text(props, "ws_password", "obs-websocket password", obs.OBS_TEXT_PASSWORD)
    return props
