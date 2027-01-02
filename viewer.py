#!/usr/bin/env python3
"""Canon EOS 5D Mark II live-view studio app.

Features: low-latency live view, capture, camera settings, delayed capture,
interval shooting with countdown/pause, ID photo crop + background + print
sheet, review/gallery, card sync/delete, histogram, quality check, config sync.
"""
import os, sys, io, time, glob, re, json, math, struct, signal, threading, subprocess
import tkinter as tk
from tkinter import messagebox, filedialog, simpledialog
from PIL import Image, ImageTk, ImageDraw, ImageFont
import numpy as np

try:
    import cv2
except Exception:
    cv2 = None

try:
    import master as master_agent
except Exception:
    master_agent = None

DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(DIR, "models")
DEFAULT_OUT = "/home/hfm/图片/DslrDashboard"
OUT = DEFAULT_OUT
CONFIG_PATH = os.path.join(DIR, "config.json")
W, H = 1024, 680
ZOOM_CHOICES = ["1x", "1.5x", "2x", "3x", "4x"]

ID_SPECS = {
    "关闭": None,
    "一寸 25×35mm": (295, 413),
    "二寸 35×49mm": (413, 579),
    "小二寸 35×45mm": (413, 531),
}
ID_BG = {
    "原图": None,
    "白底": (255, 255, 255),
    "蓝底": (67, 142, 219),
    "红底": (255, 0, 0),
}
INTERVALS = {"10 秒": 10, "30 秒": 30, "60 秒": 60, "2 分钟": 120, "5 分钟": 300}
COUNTS = {"3 张": 3, "5 张": 5, "10 张": 10, "无限": 0}

ISO_CHOICES = ["100", "125", "160", "200", "250", "320", "400", "500", "640",
               "800", "1000", "1250", "1600", "2000", "2500", "3200", "4000", "5000", "6400"]
APERTURE_CHOICES = ["4", "4.5", "5", "5.6", "6.3", "7.1", "8", "9", "10", "11",
                    "13", "14", "16", "18", "20", "22"]
EC_CHOICES = ["-2", "-1.6", "-1.3", "-1", "-0.6", "-0.3", "0", "0.3", "0.6",
              "1", "1.3", "1.6", "2"]
FOCUS_CHOICES = ["One Shot", "AI Focus", "AI Servo"]
WB_CHOICES = ["Auto", "Daylight", "Shadow", "Cloudy", "Tungsten", "Fluorescent",
              "Flash", "Manual", "Color Temperature"]
MODE_CHOICES = ["AV", "TV", "Manual"]
SHUTTER_CHOICES = ["auto"] + [
    "1/8000", "1/6400", "1/5000", "1/4000", "1/3200", "1/2500", "1/2000",
    "1/1600", "1/1250", "1/1000", "1/800", "1/640", "1/500", "1/400", "1/320",
    "1/250", "1/200", "1/160", "1/125", "1/100", "1/80", "1/60", "1/50",
    "1/40", "1/30", "1/25", "1/20", "1/15", "1/13", "1/10", "1/8", "1/6",
    "1/5", "1/4", "0.3", "0.4", "0.5", "0.6", "0.8", "1", "1.3", "1.6", "2",
    "2.5", "3.2", "4", "5", "6", "8", "10", "13", "15", "20", "25", "30"]
METER_CHOICES = ["Evaluative", "Partial", "Spot", "Center-weighted average"]
FORMAT_CHOICES = ["L", "cL", "M", "cM", "S", "cS", "RAW + L", "RAW + cL",
                  "RAW", "mRAW", "sRAW"]
DRIVE_CHOICES = ["Single", "Continuous", "Timer 2 sec", "Timer 10 sec"]
STYLE_CHOICES = ["Standard", "Portrait", "Landscape", "Neutral", "Faithful", "Monochrome"]

DEFAULT_CFG = {
    "iso": "2000", "aperture": "4", "ec": "0.3", "focusmode": "One Shot",
    "whitebalance": "Auto", "delay": "5 秒", "interval": "60 秒", "count": "无限",
    "id_spec": "关闭", "id_bg": "原图", "outdir": DEFAULT_OUT, "histogram": True,
    "mode": "AV", "shutter": "auto", "metering": "Evaluative",
    "format": "L", "drive": "Single", "style": "Neutral",
    "zoom": "1x", "id_face_auto": True, "bulb_secs": 60,
    "master_live": True, "master_grid": True, "master_grade": True,
    "master_hdr": True, "master_scene": "自动识别",
}


def load_config():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update(data)
    except Exception:
        pass
    return cfg


def readn(stream, n):
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


class Stream:
    def __init__(self):
        self.proc = None
        self.thread = None
        self.logf = None
        self.stop_ev = None
        self.lock = threading.Lock()
        self.latest = {"jpg": None, "ts": 0.0, "seq": 0, "gen": 0}
        self.gen = 0

    def start(self):
        self.stop()
        self.gen += 1
        gen = self.gen
        ev = threading.Event()
        self.stop_ev = ev
        env = os.environ.copy()
        env["LV_FRAMED"] = "1"
        self.logf = open(os.path.join(DIR, "lvstream.log"), "w")
        self.proc = subprocess.Popen([os.path.join(DIR, "lvstream")],
                                     stdout=subprocess.PIPE, stderr=self.logf,
                                     env=env, bufsize=0)
        self.thread = threading.Thread(target=self._reader,
                                       args=(self.proc, ev, gen), daemon=True)
        self.thread.start()

    def _reader(self, proc, ev, gen):
        stream = proc.stdout
        while not ev.is_set():
            hdr = readn(stream, 12)
            if hdr is None:
                break
            size, ts_us = struct.unpack("<IQ", hdr)
            if size == 0 or size > 20_000_000:
                break
            jpg = readn(stream, size)
            if jpg is None:
                break
            if ev.is_set():
                break
            with self.lock:
                self.latest = {"jpg": jpg, "ts": ts_us / 1_000_000.0,
                               "seq": self.latest["seq"] + 1, "gen": gen}

    def stop(self):
        ev = self.stop_ev
        if ev is not None:
            ev.set()
        p = self.proc
        self.proc = None
        if p is not None:
            try:
                p.terminate()
            except Exception:
                pass
            try:
                p.wait(timeout=8)
            except Exception:
                try:
                    p.kill(); p.wait(timeout=2)
                except Exception:
                    pass
        if self.logf is not None:
            try:
                self.logf.close()
            except Exception:
                pass
            self.logf = None
        if self.thread is not None:
            self.thread.join(timeout=1.0)
            self.thread = None


def run_cmd(args, timeout=30, cwd=None):
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout, cwd=cwd)
        return p.returncode, p.stdout.decode("utf-8", "ignore")
    except subprocess.TimeoutExpired as e:
        return 124, (e.stdout or b"").decode("utf-8", "ignore") + "\nTIMEOUT"


def read_camera_config():
    rc, out = run_cmd(["gphoto2", "--list-all-config"], timeout=25)
    cfg = {}
    cur = None
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("/main/"):
            cur = s
            cfg[cur] = {"current": None, "choices": []}
        elif cur and s.startswith("Current: "):
            cfg[cur]["current"] = s[len("Current: "):]
        elif cur and s.startswith("Choice: "):
            cfg[cur]["choices"].append(s[len("Choice: "):])
        elif s == "END":
            cur = None
    return cfg


def read_camera_info():
    cfg = read_camera_config()

    def cur(path):
        v = cfg.get(path, {}).get("current")
        return None if v is None else v.strip()

    info = {
        "iso": cur("/main/imgsettings/iso"),
        "whitebalance": cur("/main/imgsettings/whitebalance"),
        "ec": cur("/main/capturesettings/exposurecompensation"),
        "focusmode": cur("/main/capturesettings/focusmode"),
        "mode": cur("/main/capturesettings/autoexposuremode"),
        "shutter": cur("/main/capturesettings/shutterspeed"),
        "aperture": cur("/main/capturesettings/aperture"),
        "metering": cur("/main/capturesettings/meteringmode"),
        "format": cur("/main/imgsettings/imageformat"),
        "drive": cur("/main/capturesettings/drivemode"),
        "style": cur("/main/capturesettings/picturestyle"),
        "lens": cur("/main/status/lensname") or "",
        "battery_raw": cur("/main/status/batterylevel") or "",
        "shots": cur("/main/status/availableshots"),
    }
    m = re.search(r"(\d+)", info["battery_raw"])
    info["battery"] = int(m.group(1)) if m else None
    try:
        info["shots"] = int(info["shots"]) if info["shots"] is not None else None
    except Exception:
        info["shots"] = None
    try:
        rc, out = run_cmd(["gphoto2", "--summary"], timeout=15)
        m = re.search(r"Free Space \(Bytes\):\s*(\d+)", out)
        info["free_gb"] = round(int(m.group(1)) / (1024 ** 3), 1) if m else None
    except Exception:
        info["free_gb"] = None
    return info, cfg


def parse_card_files(out):
    folder = None
    rows = []
    for line in out.splitlines():
        s = line.strip()
        m = re.search(r"(/store_[^”\"“]+)", s)
        if m:
            folder = m.group(1).strip()
        m = re.match(r"#\d+\s+(\S+)", s)
        if m:
            name = m.group(1)
            full = (folder.rstrip("/") + "/" + name) if folder else name
            rows.append((name, full))
    return rows


def photo_key(path):
    b = os.path.basename(path)
    m = re.match(r"IMG_(\d+)", b)
    if m:
        return (0, int(m.group(1)), b)
    m = re.search(r"(\d{8}_\d{6})", b)
    if m:
        return (1, m.group(1), b)
    return (2, b, b)


def analyze_photo(path):
    im = Image.open(path).convert("L")
    a = np.asarray(im, dtype=np.float32)
    h, w = a.shape
    mean = float(a.mean())
    clip = float((a > 250).mean())

    def lap(x):
        if x.shape[0] < 3 or x.shape[1] < 3:
            return 0.0
        return float(np.var(4 * x[1:-1, 1:-1] - x[:-2, 1:-1] - x[2:, 1:-1]
                            - x[1:-1, :-2] - x[1:-1, 2:]))

    face = a[int(h * 0.08):int(h * 0.48), int(w * 0.35):int(w * 0.65)]
    fd = detect_face(path)
    if fd:
        fx, fy, fw, fh = fd
        x0, y0 = max(0, fx), max(0, fy)
        x1, y1 = min(w, fx + fw), min(h, fy + fh)
        if x1 - x0 > 8 and y1 - y0 > 8:
            face = a[y0:y1, x0:x1]
    return {"mean": mean, "clip": clip, "lap_full": lap(a), "lap_face": lap(face)}


def quality_text(path):
    try:
        m = analyze_photo(path)
    except Exception:
        return "质检失败"
    parts = []
    if m["mean"] < 95:
        parts.append(f"偏暗({m['mean']:.0f})建议+0.3EV")
    elif m["mean"] > 135:
        parts.append(f"偏亮({m['mean']:.0f})建议-0.3EV")
    elif m["clip"] > 0.02:
        parts.append(f"高光过曝({m['clip']*100:.1f}%)建议-0.3EV")
    else:
        parts.append("曝光良好")
    if m["lap_face"] >= 7.0:
        parts.append("清晰")
    else:
        parts.append(f"略糊({m['lap_face']:.1f})建议重新对焦")
    return "，".join(parts)


_face_cascades = None
_face_lock = threading.Lock()


def load_face_cascades():
    global _face_cascades
    if _face_cascades is not None:
        return _face_cascades
    cs = []
    if cv2 is not None:
        names = ("haarcascade_frontalface_alt2.xml",
                 "haarcascade_frontalface_default.xml",
                 "lbpcascade_frontalface_improved.xml")
        for fn in names:
            p = os.path.join(MODELS_DIR, fn)
            if os.path.exists(p):
                try:
                    c = cv2.CascadeClassifier(p)
                    if not c.empty():
                        cs.append(c)
                except Exception:
                    pass
    _face_cascades = cs
    return cs


def detect_face(img, fast=False):
    """Return (x, y, w, h) of the largest detected face in img pixel coords."""
    if cv2 is None:
        return None
    try:
        if isinstance(img, (str, os.PathLike)):
            im = Image.open(img)
            im.load()
        else:
            im = img
        rgb = np.asarray(im.convert("RGB"))
        h0, w0 = rgb.shape[:2]
        if h0 < 8 or w0 < 8:
            return None
        maxdim = 420 if fast else 900
        sc = min(1.0, maxdim / float(max(w0, h0)))
        if sc < 1.0:
            small = cv2.resize(rgb, (max(1, int(w0 * sc)), max(1, int(h0 * sc))),
                               interpolation=cv2.INTER_AREA)
        else:
            small = rgb
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        gray = cv2.equalizeHist(gray)
        cs = load_face_cascades()
        if not cs:
            return None
        use = cs[-1:] if (fast and len(cs) > 1) else cs
        minsz = max(24, int(min(gray.shape[:2]) * 0.07))
        best = None
        with _face_lock:
            for c in use:
                faces = c.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=5,
                                           minSize=(minsz, minsz))
                for (x, y, w, h) in faces:
                    if best is None or w * h > best[2] * best[3]:
                        best = (x, y, w, h)
                if best is not None and len(use) > 1:
                    break
        if best is None:
            return None
        x, y, w, h = best
        return (int(x / sc), int(y / sc), int(w / sc), int(h / sc))
    except Exception:
        return None


def id_crop_box(size, face, spec):
    """Compute a crop box (x0,y0,x1,y1) around face matching ID photo aspect."""
    w0, h0 = size
    tw, th = spec
    ratio = tw / float(th)
    fx, fy, fw, fh = face
    ch = fh * 2.45
    cw = ch * ratio
    if cw < fw * 1.7:
        cw = fw * 1.7
        ch = cw / ratio
    if cw > w0:
        cw = float(w0); ch = cw / ratio
    if ch > h0:
        ch = float(h0); cw = ch * ratio
    cx = fx + fw / 2.0
    x0 = cx - cw / 2.0
    y0 = fy - fh * 0.68
    x0 = max(0.0, min(x0, w0 - cw))
    y0 = max(0.0, min(y0, h0 - ch))
    x1 = min(float(w0), x0 + cw)
    y1 = min(float(h0), y0 + ch)
    return (int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1)))


def make_print_sheet(id_img, spec, ts):
    sheet_w, sheet_h = 1800, 1200  # 6 inch @ 300dpi
    sheet = Image.new("RGB", (sheet_w, sheet_h), (255, 255, 255))
    tw, th = id_img.size
    margin, gap = 30, 15
    cols = max(1, (sheet_w - 2 * margin + gap) // (tw + gap))
    rows = max(1, (sheet_h - 2 * margin + gap) // (th + gap))
    grid_w = cols * tw + (cols - 1) * gap
    grid_h = rows * th + (rows - 1) * gap
    ox = (sheet_w - grid_w) // 2
    oy = (sheet_h - grid_h) // 2
    for r in range(rows):
        for c in range(cols):
            sheet.paste(id_img, (ox + c * (tw + gap), oy + r * (th + gap)))
    path = os.path.join(OUT, f"idphoto_print6_{tw}x{th}_{ts}.jpg")
    sheet.save(path, quality=95, dpi=(300, 300))
    return path, cols * rows


def replace_background(pil_img, rgb, face_hint=None):
    if cv2 is None or rgb is None:
        return pil_img
    try:
        rgb = tuple(int(x) for x in rgb)
        tw, th = pil_img.size
        arr = np.array(pil_img.convert("RGB"))[:, :, ::-1].copy()  # BGR
        h, w = arr.shape[:2]
        bgd = np.zeros((1, 65), np.float64)
        fgd = np.zeros((1, 65), np.float64)
        if face_hint is not None:
            fx, fy, fw, fh = [int(round(v)) for v in face_hint]
            mask = np.full((h, w), cv2.GC_PR_FGD, np.uint8)
            b = max(2, int(min(w, h) * 0.025))
            mask[:b, :] = cv2.GC_BGD
            mask[-b:, :] = cv2.GC_BGD
            mask[:, :b] = cv2.GC_BGD
            mask[:, -b:] = cv2.GC_BGD
            # sample background color from top corners and mark similar pixels as background
            try:
                ph = max(4, h // 12); pw = max(4, w // 6)
                samples = np.concatenate([arr[:ph, :pw].reshape(-1, 3),
                                          arr[:ph, -pw:].reshape(-1, 3)])
                bgc = np.median(samples, axis=0)
                dist = np.linalg.norm(arr.astype(np.float32) - bgc, axis=2)
                mask[dist < max(w, h) * 0.18] = cv2.GC_BGD
                mask[min(h, fy + int(fh * 1.2)):, max(0, fx - int(fw * 0.2)):
                     min(w, fx + fw + int(fw * 0.2))] = cv2.GC_PR_FGD
            except Exception:
                pass
            if fw > 4 and fh > 4:
                center = (fx + fw // 2, fy + fh // 2)
                axes = (max(2, int(fw * 0.42)), max(2, int(fh * 0.48)))
                cv2.ellipse(mask, center, axes, 0, 0, 360, cv2.GC_FGD, -1)
                cv2.ellipse(mask, (fx + fw // 2, fy + int(fh * 0.1)),
                            (max(2, int(fw * 0.70)), max(2, int(fh * 0.55))),
                            0, 0, 360, cv2.GC_PR_FGD, -1)
                top = max(0, fy + fh)
                left = max(0, fx - int(fw * 0.60))
                right = min(w, fx + fw + int(fw * 0.60))
                bottom = max(0, h - b)
                if right > left and bottom > top:
                    cv2.rectangle(mask, (left, top), (right, bottom), cv2.GC_PR_FGD, -1)
            cv2.grabCut(arr, mask, None, bgd, fgd, 6, cv2.GC_INIT_WITH_MASK)
        else:
            margin = max(2, int(min(w, h) * 0.04))
            mask = np.zeros((h, w), np.uint8)
            rect = (margin, margin, w - 2 * margin, h - 2 * margin)
            cv2.grabCut(arr, mask, rect, bgd, fgd, 4, cv2.GC_INIT_WITH_RECT)
        fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 1, 0).astype(np.uint8)
        # keep significant foreground components near the subject
        n, labels, stats, _ = cv2.connectedComponentsWithStats(fg, 8)
        if n > 1:
            keep = np.zeros_like(fg)
            if face_hint is not None:
                fx, fy, fw, fh = [int(round(v)) for v in face_hint]
                for i in range(1, n):
                    x, y, ww, hh, area = stats[i]
                    if area < w * h * 0.005:
                        continue
                    ox = max(0, min(x + ww, fx + fw) - max(x, fx))
                    oy = max(0, min(y + hh, fy + fh) - max(y, fy))
                    cx = x + ww / 2.0
                    if ox * oy > 0 or (abs(cx - w / 2.0) < w * 0.3 and y + hh > fy + fh * 0.8):
                        keep[labels == i] = 1
            else:
                seed = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
                keep = (labels == seed).astype(np.uint8)
            if keep.any():
                fg = keep
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, k, iterations=2)
        fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, k)
        alpha = cv2.GaussianBlur(fg.astype(np.float32), (0, 0), 1.5)[:, :, None]
        bg = np.full_like(arr, rgb[::-1], dtype=np.uint8)
        out_bgr = (arr.astype(np.float32) * alpha + bg.astype(np.float32) * (1 - alpha)).astype(np.uint8)
        out = Image.fromarray(out_bgr[:, :, ::-1])
        return out.resize((tw, th), Image.LANCZOS)
    except Exception:
        return pil_img


class App:
    def __init__(self):
        global OUT
        self.cfg = load_config()
        OUT = self.cfg.get("outdir", DEFAULT_OUT)
        try:
            os.makedirs(OUT, exist_ok=True)
        except Exception:
            pass

        self.root = tk.Tk()
        self.root.title("相机实时取景（实时）")
        self.root.configure(bg="black")
        self.root.geometry("1290x770+70+40")
        self.root.resizable(False, False)
        self.stream = Stream()
        self.cam_lock = threading.Lock()
        self.busy = False
        self.interval_active = False
        self.interval_paused = False
        self.interval_stop = None
        self.interval_pause = None
        self.interval_thread = None
        self.last_interval_files = []
        self.pending_sync = []
        self.widgets = []
        self.vars = {}
        self.menus = {}
        self.seq_seen = -1
        self.seq_gen = 0
        self.photo = None
        self.frames = 0
        self.frame_times = []
        self.t0 = time.monotonic()
        self.last_lat = 0.0
        self.last_ui = 0.0
        self.last_log = 0.0
        self.last_reconnect = 0.0
        self.reconnecting = False
        self.stopping = False
        self.cam_state = {}
        self.camcfg = {}
        self.face_res = None
        self.face_busy = False
        self.face_last = 0.0
        try:
            self.bulb_secs = int(self.cfg.get("bulb_secs", 60))
        except Exception:
            self.bulb_secs = 60
        self.more_state = {
            "mode": self.cfg.get("mode", "AV"),
            "shutter": self.cfg.get("shutter", "auto"),
            "metering": self.cfg.get("metering", "Evaluative"),
            "format": self.cfg.get("format", "L"),
            "drive": self.cfg.get("drive", "Single"),
            "style": self.cfg.get("style", "Neutral"),
        }
        self.outdir_var = tk.StringVar(value=OUT)
        self.hist_var = tk.BooleanVar(value=bool(self.cfg.get("histogram", True)))
        self.auto_face_var = tk.BooleanVar(value=bool(self.cfg.get("id_face_auto", True)))
        # ---- 摄影大师智能体状态 ----
        self.master_live_var = tk.BooleanVar(value=bool(self.cfg.get("master_live", True)))
        self.master_grid_var = tk.BooleanVar(value=bool(self.cfg.get("master_grid", True)))
        self.master_grade_var = tk.BooleanVar(value=bool(self.cfg.get("master_grade", True)))
        self.master_hdr_var = tk.BooleanVar(value=bool(self.cfg.get("master_hdr", True)))
        self.master_scene_var = tk.StringVar(value=self.cfg.get("master_scene", "自动识别"))
        self.master_result = None
        self.master_busy = False
        self.master_last = 0.0
        self.master_ui_ts = 0.0
        self.last_master_photo = None
        self.last_recipe = None
        self._cjk_fonts = {}

        root = self.root
        left = tk.Frame(root, bg="black")
        left.pack(side="left", fill="both")
        self.img_label = tk.Label(left, bg="black", bd=0, highlightthickness=0)
        self.img_label.pack(side="top")
        self.fps_label = tk.Label(left, text="连接中…", bg="black", fg="#8f8",
                                  height=1, font=("DejaVu Sans", 10))
        self.fps_label.pack(side="bottom", fill="x")
        self.cam_label = tk.Label(left, text="相机状态：读取中…", bg="black", fg="#9cf",
                                  height=1, font=("DejaVu Sans", 10))
        self.cam_label.pack(side="bottom", fill="x")

        panel_outer = tk.Frame(root, bg="#202020", width=266)
        panel_outer.pack(side="right", fill="y")
        panel_outer.pack_propagate(False)
        self.panel = panel_outer

        tabbar = tk.Frame(panel_outer, bg="#161616")
        tabbar.pack(side="top", fill="x")
        self.tab_cam_btn = tk.Button(tabbar, text="📷 相机", relief="flat",
                                     bg="#2d7ef7", fg="white", height=1,
                                     activebackground="#3d8bf7", activeforeground="white",
                                     font=("DejaVu Sans", 10, "bold"),
                                     command=lambda: self.switch_tab("cam"))
        self.tab_cam_btn.pack(side="left", fill="x", expand=True, padx=(2, 1), pady=2)
        self.tab_master_btn = tk.Button(tabbar, text="🎓 大师智能体", relief="flat",
                                        bg="#333", fg="#ddd", height=1,
                                        activebackground="#444", activeforeground="white",
                                        font=("DejaVu Sans", 10, "bold"),
                                        command=lambda: self.switch_tab("master"))
        self.tab_master_btn.pack(side="left", fill="x", expand=True, padx=(1, 2), pady=2)

        self.status = tk.Label(panel_outer, text="启动中…", bg="#202020", fg="#ddd",
                               wraplength=236, justify="left", font=("DejaVu Sans", 9))
        self.status.pack(side="bottom", fill="x", padx=10, pady=(4, 6))

        self.cam_page = tk.Frame(panel_outer, bg="#202020")
        self.master_page = tk.Frame(panel_outer, bg="#202020")
        self.cam_page.pack(side="top", fill="both", expand=True)
        panel = self.cam_page

        tk.Label(panel, text="相机控制", bg="#202020", fg="white",
                 font=("DejaVu Sans", 13, "bold")).pack(pady=(2, 1))

        self.capture_btn = tk.Button(panel, text="📷 拍照", height=2,
                                     bg="#2d7ef7", fg="white",
                                     activebackground="#4a91ff", activeforeground="white",
                                     font=("DejaVu Sans", 12, "bold"),
                                     relief="flat", command=self.on_capture)
        self.capture_btn.pack(fill="x", padx=16, pady=(0, 2))
        self.widgets.append(self.capture_btn)

        self._button_row(panel, [("自动对焦", self.on_af), ("更多参数…", self.open_more_dialog)])

        self._add_menu(panel, "ISO", "/main/imgsettings/iso", ISO_CHOICES,
                       self.cfg.get("iso", "2000"))
        self._add_menu(panel, "光圈", "/main/capturesettings/aperture", APERTURE_CHOICES,
                       self.cfg.get("aperture", "4"))
        self._add_menu(panel, "曝光补偿", "/main/capturesettings/exposurecompensation", EC_CHOICES,
                       self.cfg.get("ec", "0.3"))
        self._add_menu(panel, "对焦模式", "/main/capturesettings/focusmode", FOCUS_CHOICES,
                       self.cfg.get("focusmode", "One Shot"))
        self._add_menu(panel, "白平衡", "/main/imgsettings/whitebalance", WB_CHOICES,
                       self.cfg.get("whitebalance", "Auto"))
        self._add_choice(panel, "预览缩放", ZOOM_CHOICES, self.cfg.get("zoom", "1x"), "zoom",
                         command=self.on_zoom_change)

        self._add_choice(panel, "延时", ["2 秒", "5 秒", "10 秒"], self.cfg.get("delay", "5 秒"), "delay")
        self._full_button(panel, "延时拍照", self.on_delayed_capture)

        self._add_choice(panel, "间隔", list(INTERVALS.keys()), self.cfg.get("interval", "60 秒"), "interval")
        self._add_choice(panel, "张数", list(COUNTS.keys()), self.cfg.get("count", "无限"), "count")
        self.interval_btn = self._row_button(panel, "开始定时", self.toggle_interval)
        self.pause_btn = self._row_button(panel, "暂停", self.toggle_pause)
        self.pause_btn.configure(state="disabled")

        self._add_choice(panel, "证件照", list(ID_SPECS.keys()), self.cfg.get("id_spec", "关闭"),
                         "id_spec", command=self.on_id_spec_change)
        self._add_choice(panel, "底色", list(ID_BG.keys()), self.cfg.get("id_bg", "原图"), "id_bg")
        opt_row = tk.Frame(panel, bg="#202020")
        opt_row.pack(fill="x", padx=16, pady=(0, 1))
        self.auto_face_cb = tk.Checkbutton(opt_row, text="自动人脸裁剪", variable=self.auto_face_var,
                                           bg="#202020", fg="#bbb", selectcolor="#202020",
                                           activebackground="#202020", activeforeground="white",
                                           command=self.save_prefs)
        self.auto_face_cb.pack(side="left")
        self.hist_cb = tk.Checkbutton(opt_row, text="直方图/过曝", variable=self.hist_var,
                                      bg="#202020", fg="#bbb", selectcolor="#202020",
                                      activebackground="#202020", activeforeground="white",
                                      command=self.save_prefs)
        self.hist_cb.pack(side="left", padx=(6, 0))
        self._button_row(panel, [("拍证件照", self.on_id_capture), ("合成视频", self.on_make_video)])

        self._button_row(panel, [("回看", self.on_browse), ("打开文件夹", self.open_folder)])
        self._button_row(panel, [("删除上一张", self.on_delete_last), ("同步卡照片", self.on_sync_card)])

        self._build_master_page(self.master_page)

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.root.after(0, self.on_close))
        root.bind_all("<space>", lambda e: self.on_capture())
        root.bind_all("<Key-a>", lambda e: self.on_af())
        root.bind_all("<F11>", lambda e: self.toggle_fullscreen())
        root.bind_all("<Escape>", lambda e: self.root.attributes("-fullscreen", False))
        root.bind_all("<F9>", lambda e: self.toggle_panel())
        root.bind_all("<plus>", lambda e: self.step_zoom(1))
        root.bind_all("<equal>", lambda e: self.step_zoom(1))
        root.bind_all("<minus>", lambda e: self.step_zoom(-1))
        root.bind_all("<Key-0>", lambda e: self.set_zoom("1x"))
        root.bind_all("<F8>", lambda e: self.on_master_capture())
        root.bind_all("<F7>", lambda e: self.on_master_apply())
        root.bind_all("<F6>", lambda e: self.on_master_critique())

        threading.Thread(target=self._startup, daemon=True).start()
        self.root.after(4, self.tick)

    # ---------- UI helpers ----------
    def _row_button(self, parent, text, command):
        row = tk.Frame(parent, bg="#202020")
        row.pack(fill="x", padx=16, pady=0)
        btn = tk.Button(row, text=text, height=1, command=command)
        btn.pack(side="left", fill="x", expand=True)
        self.widgets.append(btn)
        return btn

    def _button_row(self, parent, items):
        row = tk.Frame(parent, bg="#202020")
        row.pack(fill="x", padx=16, pady=0)
        out = []
        for text, cmd in items:
            btn = tk.Button(row, text=text, height=1, command=cmd)
            btn.pack(side="left", fill="x", expand=True, padx=(0, 2))
            self.widgets.append(btn)
            out.append(btn)
        return out

    def _full_button(self, parent, text, command):
        btn = tk.Button(parent, text=text, height=1, command=command)
        btn.pack(fill="x", padx=16, pady=1)
        self.widgets.append(btn)
        return btn

    def _add_menu(self, parent, label, cfg_key, values, default):
        row = tk.Frame(parent, bg="#202020")
        row.pack(fill="x", padx=16, pady=1)
        tk.Label(row, text=label, bg="#202020", fg="#bbb", width=8, anchor="w",
                 font=("DejaVu Sans", 10)).pack(side="left")
        var = tk.StringVar(value=default)
        menu = tk.OptionMenu(row, var, *values,
                             command=lambda v, k=cfg_key, n=label: self.on_set(k, v, n))
        menu.configure(width=10, bg="#333", fg="white", activebackground="#444",
                       activeforeground="white", highlightthickness=0, relief="flat")
        menu["menu"].configure(bg="#333", fg="white", activebackground="#2d7ef7",
                               activeforeground="white")
        menu.pack(side="right", fill="x", expand=True)
        self.vars[cfg_key] = var
        self.menus[cfg_key] = menu
        self.widgets.append(menu)

    def _add_choice(self, parent, label, values, default, name, command=None):
        row = tk.Frame(parent, bg="#202020")
        row.pack(fill="x", padx=16, pady=1)
        tk.Label(row, text=label, bg="#202020", fg="#bbb", width=8, anchor="w",
                 font=("DejaVu Sans", 10)).pack(side="left")
        var = tk.StringVar(value=default)
        if command is not None:
            cb = command
        else:
            cb = lambda v, n=name: self.on_choice_change(n, v)
        menu = tk.OptionMenu(row, var, *values, command=cb)
        menu.configure(width=10, bg="#333", fg="white", activebackground="#444",
                       activeforeground="white", highlightthickness=0, relief="flat")
        menu["menu"].configure(bg="#333", fg="white", activebackground="#2d7ef7",
                               activeforeground="white")
        menu.pack(side="right", fill="x", expand=True)
        self.vars[name] = var
        self.menus[name] = menu
        self.widgets.append(menu)

    def on_choice_change(self, name, value):
        if name == "id_spec":
            self.on_id_spec_change(value)
        self.save_prefs()

    def save_prefs(self):
        cfg = dict(DEFAULT_CFG)
        for path, var in self.vars.items():
            if path.startswith("/main/"):
                if path.endswith("/iso"):
                    cfg["iso"] = var.get()
                elif path.endswith("/aperture"):
                    cfg["aperture"] = var.get()
                elif path.endswith("/exposurecompensation"):
                    cfg["ec"] = var.get()
                elif path.endswith("/focusmode"):
                    cfg["focusmode"] = var.get()
                elif path.endswith("/whitebalance"):
                    cfg["whitebalance"] = var.get()
        for key in ("delay", "interval", "count", "id_spec", "id_bg", "zoom"):
            if key in self.vars:
                cfg[key] = self.vars[key].get()
        cfg["outdir"] = self.outdir_var.get()
        cfg["histogram"] = bool(self.hist_var.get())
        cfg["id_face_auto"] = bool(self.auto_face_var.get())
        cfg["bulb_secs"] = int(getattr(self, "bulb_secs", 60))
        if hasattr(self, "master_live_var"):
            cfg["master_live"] = bool(self.master_live_var.get())
            cfg["master_grid"] = bool(self.master_grid_var.get())
            cfg["master_grade"] = bool(self.master_grade_var.get())
            cfg["master_hdr"] = bool(self.master_hdr_var.get())
            cfg["master_scene"] = self.master_scene_var.get()
        cfg.update(self.more_state)
        try:
            tmp = CONFIG_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CONFIG_PATH)
        except Exception:
            pass

    def set_status(self, text):
        self.status.configure(text=text)

    def _set_busy(self, busy):
        self.busy = busy
        st = "disabled" if busy else "normal"
        for w in self.widgets:
            try:
                w.configure(state=st)
            except Exception:
                pass

    def zoom_value(self):
        try:
            return float(self.vars["zoom"].get().rstrip("x"))
        except Exception:
            return 1.0

    def set_zoom(self, val):
        if "zoom" in self.vars:
            self.vars["zoom"].set(val)
            self.face_res = None
            self.save_prefs()

    def step_zoom(self, step):
        if "zoom" not in self.vars:
            return
        cur = self.vars["zoom"].get()
        try:
            i = ZOOM_CHOICES.index(cur)
        except ValueError:
            i = 0
        i = max(0, min(len(ZOOM_CHOICES) - 1, i + step))
        self.set_zoom(ZOOM_CHOICES[i])

    def on_zoom_change(self, value):
        self.face_res = None
        self.save_prefs()
        self.set_status(f"预览缩放 {value}")

    def toggle_fullscreen(self):
        cur = bool(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not cur)

    def toggle_panel(self):
        if self.panel.winfo_ismapped():
            self.panel.pack_forget()
        else:
            self.panel.pack(side="right", fill="y")

    # ---------- 摄影大师智能体 ----------
    def switch_tab(self, which):
        if which == "cam":
            self.master_page.pack_forget()
            self.cam_page.pack(side="top", fill="both", expand=True)
            self.tab_cam_btn.configure(bg="#2d7ef7", fg="white")
            self.tab_master_btn.configure(bg="#333", fg="#ddd")
        else:
            self.cam_page.pack_forget()
            self.master_page.pack(side="top", fill="both", expand=True)
            self.tab_master_btn.configure(bg="#c8a24a", fg="#1a1a1a")
            self.tab_cam_btn.configure(bg="#333", fg="#ddd")

    def _cjk_font(self, size, bold=False):
        key = (size, bold)
        if key in self._cjk_fonts:
            return self._cjk_fonts[key]
        cands = [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold
            else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
        f = None
        for p in cands:
            if os.path.exists(p):
                try:
                    f = ImageFont.truetype(p, size)
                    break
                except Exception:
                    pass
        if f is None:
            f = ImageFont.load_default()
        self._cjk_fonts[key] = f
        return f

    def _build_master_page(self, page):
        tk.Label(page, text="🎓 摄影大师智能体", bg="#202020", fg="#f0d080",
                 font=("DejaVu Sans", 13, "bold")).pack(pady=(6, 2))
        scenes = list(master_agent.SCENES.values()) if master_agent is not None else ["自动识别"]
        cur_scene = self.master_scene_var.get()
        if cur_scene not in scenes:
            cur_scene = scenes[0]
            self.master_scene_var.set(cur_scene)

        row = tk.Frame(page, bg="#202020")
        row.pack(fill="x", padx=14, pady=1)
        tk.Label(row, text="场景", bg="#202020", fg="#bbb", width=3, anchor="w",
                 font=("DejaVu Sans", 10)).pack(side="left")
        menu = tk.OptionMenu(row, self.master_scene_var, *scenes,
                             command=self._on_master_scene_change)
        menu.configure(width=13, bg="#333", fg="white", activebackground="#444",
                       activeforeground="white", highlightthickness=0, relief="flat")
        menu["menu"].configure(bg="#333", fg="white", activebackground="#c8a24a",
                               activeforeground="#111")
        menu.pack(side="right", fill="x", expand=True)
        self.menus["master_scene"] = menu

        opts1 = tk.Frame(page, bg="#202020")
        opts1.pack(fill="x", padx=12, pady=(2, 0))
        for text, var, key in (("实时指导", self.master_live_var, "live"),
                               ("构图辅助线", self.master_grid_var, "grid"),
                               ("自动调色", self.master_grade_var, "grade"),
                               ("HDR包围", self.master_hdr_var, "hdr")):
            cb = tk.Checkbutton(opts1, text=text, variable=var, bg="#202020", fg="#bbb",
                                selectcolor="#202020", activebackground="#202020",
                                activeforeground="white", font=("DejaVu Sans", 9),
                                command=self._on_master_toggle)
            cb.pack(side="left", padx=(0, 2))

        btn = tk.Button(page, text="✨ 大师拍摄（一键成片）", height=2,
                        bg="#c8a24a", fg="#1a1a1a", activebackground="#e0bb63",
                        activeforeground="#111", font=("DejaVu Sans", 11, "bold"),
                        relief="flat", command=self.on_master_capture)
        btn.pack(fill="x", padx=14, pady=(5, 2))
        self.widgets.append(btn)

        row2 = tk.Frame(page, bg="#202020")
        row2.pack(fill="x", padx=14, pady=1)
        for text, cmd in (("应用大师参数", self.on_master_apply),
                          ("点评上一张", self.on_master_critique)):
            b = tk.Button(row2, text=text, height=1, command=cmd)
            b.pack(side="left", fill="x", expand=True, padx=(0, 2))
            self.widgets.append(b)
        b = tk.Button(page, text="大师心法 / 参数说明…", height=1,
                      command=self.on_master_guide)
        b.pack(fill="x", padx=14, pady=(1, 2))
        self.widgets.append(b)

        self.master_scene_lbl = tk.Label(page, text="场景：等待分析…", bg="#202020",
                                         fg="#9fe0ff", anchor="w",
                                         font=("DejaVu Sans", 10, "bold"))
        self.master_scene_lbl.pack(fill="x", padx=14, pady=(4, 0))
        self.master_score_lbl = tk.Label(page, text="综合评分：—", bg="#202020",
                                         fg="#f0d080", anchor="w",
                                         font=("DejaVu Sans", 10))
        self.master_score_lbl.pack(fill="x", padx=14, pady=(0, 2))

        self.master_tips_lbl = tk.Label(page, text="打开实时指导后，大师智能体会在这里实时点评画面。",
                                        bg="#1b1b1b", fg="#e6e6e6", justify="left",
                                        anchor="nw", wraplength=236,
                                        font=("DejaVu Sans", 9), padx=6, pady=6)
        self.master_tips_lbl.pack(fill="both", expand=True, padx=12, pady=2)

        self.master_quote_lbl = tk.Label(page, text="", bg="#202020", fg="#b9a06a",
                                         justify="left", anchor="w", wraplength=236,
                                         font=("DejaVu Sans", 9))
        self.master_quote_lbl.pack(fill="x", padx=14, pady=(2, 4))

    def _on_master_scene_change(self, value):
        self.master_result = None
        self.master_last = 0.0
        self.save_prefs()
        if value != "自动识别":
            self.set_status(f"大师场景已锁定：{value}")
        else:
            self.set_status("大师场景：自动识别")

    def _on_master_toggle(self):
        self.master_last = 0.0
        self.save_prefs()
        if not self.master_live_var.get():
            self.master_result = None
            try:
                self.master_tips_lbl.configure(text="实时指导已关闭（点上方复选框可重新开启）")
            except Exception:
                pass

    def _maybe_master_analyze(self, im, now):
        if master_agent is None:
            return
        if not self.master_live_var.get():
            return
        if self.master_busy or now - self.master_last < 0.8:
            return
        self.master_last = now
        self.master_busy = True
        snap = im.copy()
        override = master_agent.SCENE_UI.get(self.master_scene_var.get(), "auto")

        def work():
            try:
                res = master_agent.analyze(snap, fast=True, override=override)
                self.master_result = res
            except Exception:
                pass
            finally:
                self.master_busy = False
        threading.Thread(target=work, daemon=True).start()

    def _update_master_panel(self, res):
        if not res or master_agent is None:
            return
        try:
            m = res.get("metrics", {})
            sc = res.get("scene_name", "—")
            total = float(res.get("total", 0) or 0)
            grade = res.get("grade", "—")
            self.master_scene_lbl.configure(text=f"场景：{sc}    等级：{grade}")
            self.master_score_lbl.configure(text=f"综合评分：{total:.0f}/100")
            lines = []
            hints = res.get("hints") or []
            for h in hints[:4]:
                prefix = {"warn": "⚠ ", "tip": "▸ ", "master": "✦ "}.get(h.get("level"), "▸ ")
                lines.append(prefix + h.get("text", ""))
            if not lines:
                lines.append(res.get("lesson", ""))
            self.master_tips_lbl.configure(text="\n".join(lines))
            mk = res.get("master") or {}
            if mk:
                self.master_quote_lbl.configure(
                    text=f"{mk.get('name', '')}\n“{mk.get('quote', '')}”")
        except Exception:
            pass

    def draw_master_overlay(self, im, res, grid_only=False):
        try:
            w, h = im.size
            ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            if self.master_grid_var.get():
                for i in (1, 2):
                    x = w * i // 3
                    y = h * i // 3
                    d.line([(x, 0), (x, h)], fill=(255, 255, 255, 52), width=1)
                    d.line([(0, y), (w, y)], fill=(255, 255, 255, 52), width=1)
                for fx in (1 / 3.0, 2 / 3.0):
                    for fy in (1 / 3.0, 2 / 3.0):
                        cx, cy = int(w * fx), int(h * fy)
                        d.line([(cx - 6, cy), (cx + 6, cy)], fill=(255, 215, 0, 130), width=1)
                        d.line([(cx, cy - 6), (cx, cy + 6)], fill=(255, 215, 0, 130), width=1)
            if grid_only:
                return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
            m = res.get("metrics", {})
            fb = m.get("face_box")
            if fb:
                x0 = fb[0] * w
                y0 = fb[1] * h
                x1 = (fb[0] + fb[2]) * w
                y1 = (fb[1] + fb[3]) * h
                d.rectangle([x0, y0, x1, y1], outline=(255, 215, 0, 210), width=2)
                ey = y0 + (y1 - y0) * 0.38
                d.line([(x0, ey), (x1, ey)], fill=(0, 255, 150, 150), width=1)
            if m.get("horizon_found"):
                tilt = float(m.get("tilt", 0) or 0)
                cx = w // 2
                cy = 36
                half = 54
                if abs(tilt) < 1.0:
                    col = (80, 255, 120, 220)
                elif abs(tilt) < 2.5:
                    col = (255, 215, 0, 230)
                else:
                    col = (255, 110, 80, 240)
                d.line([(cx - half, cy), (cx + half, cy)], fill=(255, 255, 255, 110), width=1)
                a = math.radians(tilt)
                dx = half * math.cos(a)
                dy = half * math.sin(a)
                d.line([(cx - dx, cy - dy), (cx + dx, cy + dy)], fill=col, width=3)
                f12 = self._cjk_font(12)
                txt = f"水平 {tilt:+.1f}°"
                tw = d.textlength(txt, font=f12)
                d.text((cx - tw / 2.0, cy + 8), txt, fill=col, font=f12)
            # 场景/评分徽标
            f_b = self._cjk_font(14, True)
            f_s = self._cjk_font(12)
            scene = res.get("scene_name", "—")
            total = float(res.get("total", 0) or 0)
            grade = res.get("grade", "—")
            gcol = {"S": (255, 215, 0, 255), "A": (120, 255, 150, 255),
                    "B": (150, 210, 255, 255), "C": (255, 200, 120, 255),
                    "D": (255, 120, 120, 255)}.get(grade, (220, 220, 220, 255))
            line1 = f"{scene}  {total:.0f}分"
            line2 = f"等级 {grade}"
            bw = int(d.textlength(line1, font=f_b)) + int(d.textlength(line2, font=f_s)) + 34
            d.rounded_rectangle([10, 10, 10 + bw, 52], radius=6,
                                fill=(0, 0, 0, 155), outline=gcol, width=1)
            d.text((18, 15), line1, fill=(255, 255, 255, 245), font=f_b)
            d.text((18 + bw - int(d.textlength(line2, font=f_s)) - 10, 30),
                   line2, fill=gcol, font=f_s)
            # 建议横幅
            hints = res.get("hints") or []
            tips = [hh for hh in hints if hh.get("level") in ("warn", "tip")][:2]
            if not tips:
                tips = [hh for hh in hints if hh.get("level") == "master"][:1]
            if tips:
                f_h = self._cjk_font(13)
                maxw = w - 52
                lines = []
                for hh in tips:
                    prefix = "⚠ " if hh.get("level") == "warn" else (
                        "✦ " if hh.get("level") == "master" else "▸ ")
                    txt = prefix + hh.get("text", "")
                    cur = ""
                    for ch in txt:
                        if d.textlength(cur + ch, font=f_h) > maxw:
                            lines.append(cur)
                            cur = ch
                        else:
                            cur += ch
                    if cur:
                        lines.append(cur)
                    if len(lines) >= 3:
                        break
                lines = lines[:3]
                if lines:
                    lh = 21
                    bh = 12 + len(lines) * lh
                    y0 = h - bh - 10
                    d.rounded_rectangle([12, y0, w - 12, h - 10], radius=8,
                                        fill=(0, 0, 0, 165))
                    yy = y0 + 6
                    for ln in lines:
                        if ln.startswith("⚠"):
                            c2 = (255, 190, 110, 255)
                        elif ln.startswith("✦"):
                            c2 = (255, 225, 150, 255)
                        else:
                            c2 = (190, 235, 255, 255)
                        d.text((20, yy), ln, fill=c2, font=f_h)
                        yy += lh
            return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
        except Exception:
            return im

    def on_master_apply(self):
        if master_agent is None:
            self.set_status("大师智能体模块不可用")
            return
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        override = master_agent.SCENE_UI.get(self.master_scene_var.get(), "auto")
        res = self.master_result
        if res is None or (override != "auto" and res.get("scene") != override):
            with self.stream.lock:
                latest = dict(self.stream.latest)
            if latest.get("jpg"):
                try:
                    im = Image.open(io.BytesIO(latest["jpg"]))
                    im.load()
                    res = master_agent.analyze(im.convert("RGB"), fast=True,
                                               override=override)
                    self.master_result = res
                except Exception:
                    pass
        if not res:
            self.set_status("还没有画面可分析，请等实时取景启动")
            return
        scene = override if override != "auto" else res.get("scene", "general")
        rec = master_agent.recommend(scene, res.get("metrics", {}),
                                     self.camcfg, self.cam_state)
        self.last_recipe = rec
        settings = rec["settings"]

        def fn():
            errs = []
            for k in master_agent.SETTING_ORDER:
                if k in settings:
                    rc, out = run_cmd(["gphoto2", "--set-config", f"{k}={settings[k]}"],
                                      timeout=25)
                    if rc != 0:
                        errs.append(k.split("/")[-1])
            msg = f"已应用{rec['scene_name']}大师参数：{master_agent.fmt_settings(settings)}"
            if errs:
                msg += " | 未成功: " + ",".join(errs)
            return msg
        self.camera_op("大师智能体：正在应用场景参数…", fn,
                       done_cb=lambda: self.root.after(0, self._show_recipe_notes, rec))

    def _show_recipe_notes(self, rec):
        try:
            lines = [f"【{rec['scene_name']}】{master_agent.fmt_settings(rec['settings'])}"]
            lines += ["· " + x for x in rec.get("notes", [])]
            self.master_tips_lbl.configure(text="\n".join(lines))
            mk = rec.get("master") or {}
            if mk:
                self.master_quote_lbl.configure(
                    text=f"{mk.get('name', '')}\n“{mk.get('quote', '')}”")
        except Exception:
            pass

    def on_master_capture(self):
        if master_agent is None:
            self.set_status("大师智能体模块不可用")
            return
        if self.interval_active:
            self.set_status("定时拍照进行中，请先停止定时")
            return
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        snap = None
        with self.stream.lock:
            latest = dict(self.stream.latest)
        if latest.get("jpg"):
            try:
                snap = Image.open(io.BytesIO(latest["jpg"]))
                snap.load()
                snap = snap.convert("RGB")
            except Exception:
                snap = None
        override = master_agent.SCENE_UI.get(self.master_scene_var.get(), "auto")
        self._set_busy(True)
        self.set_status("大师智能体：分析场景与光线…")

        def work():
            res = None
            err = None
            try:
                pre = master_agent.analyze(snap, fast=True, override=override) if snap is not None else None
                scene_eff = override if override != "auto" else (
                    pre.get("scene") if pre else "general")
                rec = master_agent.recommend(scene_eff,
                                             pre.get("metrics") if pre else {},
                                             self.camcfg, self.cam_state)
                self.last_recipe = rec
                res = self.run_camera_job(lambda: self._master_job(rec))
            except Exception as e:
                err = str(e)

            def done():
                if err:
                    self._op_done(f"大师拍摄失败: {err[:140]}")
                else:
                    self._master_done(res)
            self.root.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    def _master_job(self, rec):
        scene = rec["scene"]
        settings = rec["settings"]

        def st(t):
            self.root.after(0, self.set_status, t)

        st("大师智能体：应用场景参数…")
        for k in master_agent.SETTING_ORDER:
            if k in settings:
                run_cmd(["gphoto2", "--set-config", f"{k}={settings[k]}"], timeout=25)
        time.sleep(0.3)

        cur_settings = dict(settings)
        best = None
        paths = []
        attempts = 0
        while attempts < 3:
            attempts += 1
            st(f"大师智能体：拍摄第 {attempts} 张…")
            f = self._capture_file()
            paths.append(f)
            ex = master_agent.read_exif(f)
            ana = master_agent.analyze(f, exif=ex,
                                       override=scene if scene != "auto" else None)
            if best is None or ana.get("total", 0) > best["analysis"].get("total", 0):
                best = {"path": f, "analysis": ana, "exif": ex}
            if master_agent.good_enough(ana, scene) or attempts >= 3:
                break
            changes, reasons = master_agent.tune_after_shot(
                ana, ex, scene, cur_settings, self.camcfg)
            if not changes:
                break
            st("大师智能体：按点评调整重拍（" + "，".join(reasons[:2]) + "）")
            for k, v in changes.items():
                run_cmd(["gphoto2", "--set-config", f"{k}={v}"], timeout=25)
                cur_settings[k] = v
            time.sleep(0.3)

        hdr_path = None
        hdr_crit = None
        mode_cur = str(cur_settings.get("/main/capturesettings/autoexposuremode", "AV")).upper()
        if rec.get("bracket") and self.master_hdr_var.get() and mode_cur in ("AV", "TV"):
            st("大师智能体：拍摄 -1/0/+1EV 包围曝光并合成 HDR…")
            try:
                base_ec = float(cur_settings.get(
                    "/main/capturesettings/exposurecompensation",
                    rec["settings"].get("/main/capturesettings/exposurecompensation", "0")))
            except Exception:
                base_ec = 0.0
            frames = []
            for delta in (-1.0, 0.0, 1.0):
                ec = master_agent._nearest_ec(base_ec + delta)
                ev = master_agent._fit_choice(
                    "/main/capturesettings/exposurecompensation", str(ec),
                    self.camcfg, str(ec))
                run_cmd(["gphoto2", "--set-config",
                         f"/main/capturesettings/exposurecompensation={ev}"], timeout=25)
                time.sleep(0.25)
                try:
                    frames.append(self._capture_file())
                except Exception:
                    pass
            try:
                base_ev = master_agent._fit_choice(
                    "/main/capturesettings/exposurecompensation", str(base_ec),
                    self.camcfg, str(base_ec))
                run_cmd(["gphoto2", "--set-config",
                         f"/main/capturesettings/exposurecompensation={base_ev}"], timeout=25)
            except Exception:
                pass
            if len(frames) >= 2:
                hdr_path = self._merge_hdr(frames)
                if hdr_path:
                    hdr_crit = master_agent.critique(
                        hdr_path, exif=master_agent.read_exif(hdr_path),
                        override=scene if scene != "auto" else None)

        final_src = hdr_path or best["path"]
        if hdr_crit is not None:
            res = hdr_crit
        else:
            res = master_agent.critique(
                final_src, exif=master_agent.read_exif(final_src),
                override=scene if scene != "auto" else None)
        graded = None
        if self.master_grade_var.get():
            st("大师智能体：按场景调色…")
            try:
                prof = rec.get("grade") or res.get("scene") or "standard"
                graded = master_agent.grade_file(final_src, prof)
            except Exception:
                graded = None
        res["recipe"] = rec
        res["graded"] = graded
        res["attempts"] = attempts
        res["hdr"] = hdr_path
        res["source"] = final_src
        res["all_paths"] = paths
        extra = []
        if attempts > 1:
            extra.append(f"闭环重拍：共 {attempts} 次，已自动选出评分最高的一张")
        if hdr_path:
            extra.append(f"HDR 合成：{os.path.basename(hdr_path)}（-1/0/+1EV 包围）")
        if graded:
            extra.append(f"大师调色（{rec.get('grade') or res.get('scene')}）：{os.path.basename(graded)}")
        extra.append(f"采用原片：{os.path.basename(final_src)}")
        res["critique"] = res.get("critique", "") + "\n" + "\n".join("· " + x for x in extra)
        if os.environ.get("MASTER_LLM_URL") or os.environ.get("MASTER_LLM_CMD"):
            st("大师智能体：生成深度点评…")
            txt = master_agent.ask_llm(
                master_agent._llm_prompt(res, res["critique"].splitlines()))
            if txt:
                res["ai_commentary"] = txt
                res["critique"] += "\n\n【AI 摄影大师补充点评】\n" + txt
        rp = os.path.join(OUT, time.strftime("master_report_%Y%m%d_%H%M%S.txt"))
        master_agent.save_report(res, rp)
        res["report_path"] = rp
        return res

    def _merge_hdr(self, frames):
        try:
            import cv2 as _cv2
            imgs = []
            for f in frames:
                im = Image.open(f)
                im.load()
                im = im.convert("RGB")
                im.thumbnail((2600, 2600), Image.LANCZOS)
                imgs.append(_cv2.cvtColor(np.asarray(im), _cv2.COLOR_RGB2BGR))
            if len(imgs) < 2:
                return None
            hh = min(x.shape[0] for x in imgs)
            ww = min(x.shape[1] for x in imgs)
            imgs = [x[:hh, :ww] for x in imgs]
            try:
                aligner = _cv2.createAlignMTB()
                aligner.process(imgs)
            except Exception:
                pass
            merger = _cv2.createMergeMertens()
            fused = merger.process(imgs)
            fused = np.clip(fused * 255.0, 0, 255).astype(np.uint8)
            outp = os.path.join(OUT, time.strftime("HDR_%Y%m%d_%H%M%S.JPG"))
            Image.fromarray(_cv2.cvtColor(fused, _cv2.COLOR_BGR2RGB)).save(
                outp, quality=95)
            return outp
        except Exception:
            return None

    def _master_done(self, res):
        self._set_busy(False)
        if not res:
            self.set_status("大师拍摄未返回结果")
            return
        self.last_master_photo = res.get("source")
        self.master_result = res
        self._update_master_panel(res)
        total = float(res.get("total", 0) or 0)
        msg = (f"大师拍摄完成：{res.get('scene_name', '')} 等级 {res.get('grade', '')} "
               f"{total:.0f}分 → {os.path.basename(res.get('source', ''))}")
        if res.get("graded"):
            msg += f"（已调色 {os.path.basename(res['graded'])}）"
        self.set_status(msg)
        self.show_master_result(res)

    def show_master_result(self, res):
        if self.stopping:
            return
        win = tk.Toplevel(self.root)
        win.title("大师点评")
        win.configure(bg="#161616")
        win.geometry("960x700")
        win.transient(self.root)
        img_path = res.get("graded") or res.get("source")
        img_label = tk.Label(win, bg="#111")
        img_label.pack(side="top", fill="x", padx=8, pady=(8, 4))
        holder = {"ph": None, "img": img_path}
        try:
            im = Image.open(img_path)
            im.load()
            im.thumbnail((920, 400), Image.LANCZOS)
            ph = ImageTk.PhotoImage(im)
            holder["ph"] = ph
            img_label.configure(image=ph)
        except Exception:
            img_label.configure(text="(无法预览)", fg="#aaa")

        body = tk.Frame(win, bg="#161616")
        body.pack(side="top", fill="both", expand=True, padx=8)
        txt = tk.Text(body, bg="#202020", fg="#eeeeee", wrap="word", relief="flat",
                      font=("DejaVu Sans", 10), padx=8, pady=6)
        sb = tk.Scrollbar(body, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.insert("1.0", res.get("critique", ""))
        txt.configure(state="disabled")

        bar = tk.Frame(win, bg="#161616")
        bar.pack(side="bottom", fill="x", padx=8, pady=6)

        def append_text(s):
            try:
                txt.configure(state="normal")
                txt.insert("end", "\n\n" + s)
                txt.see("end")
                txt.configure(state="disabled")
            except Exception:
                pass

        def ai_deep():
            if master_agent is None:
                return
            if not (os.environ.get("MASTER_LLM_URL") or os.environ.get("MASTER_LLM_CMD")):
                append_text("（未配置 AI 接口：可设置环境变量 MASTER_LLM_URL + MASTER_LLM_MODEL 或 MASTER_LLM_CMD 启用深度点评）")
                return
            append_text("正在请 AI 摄影大师深度点评…")

            def w():
                t = master_agent.ask_llm(
                    master_agent._llm_prompt(res, res.get("critique", "").splitlines()))
                self.root.after(0, append_text, ("【AI 摄影大师补充点评】\n" + t) if t else "AI 点评暂不可用")
            threading.Thread(target=w, daemon=True).start()

        if res.get("graded"):
            def show_graded():
                try:
                    im2 = Image.open(res["graded"])
                    im2.load()
                    im2.thumbnail((920, 400), Image.LANCZOS)
                    ph = ImageTk.PhotoImage(im2)
                    holder["ph"] = ph
                    img_label.configure(image=ph)
                except Exception:
                    pass

            def show_orig():
                try:
                    im2 = Image.open(res["source"])
                    im2.load()
                    im2.thumbnail((920, 400), Image.LANCZOS)
                    ph = ImageTk.PhotoImage(im2)
                    holder["ph"] = ph
                    img_label.configure(image=ph)
                except Exception:
                    pass
            tk.Button(bar, text="看原片", command=show_orig).pack(side="left", padx=3)
            tk.Button(bar, text="看调色后", command=show_graded).pack(side="left", padx=3)
        tk.Button(bar, text="AI 深度点评", command=ai_deep).pack(side="left", padx=3)
        tk.Button(bar, text="打开文件夹", command=self.open_folder).pack(side="left", padx=3)
        tk.Button(bar, text="关闭", command=win.destroy).pack(side="right", padx=3)

    def on_master_critique(self):
        if master_agent is None:
            self.set_status("大师智能体模块不可用")
            return
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        files = sorted(glob.glob(os.path.join(OUT, "IMG_*.JPG")), key=photo_key)
        path = self.last_master_photo if (
            self.last_master_photo and os.path.exists(self.last_master_photo)) else (
            files[-1] if files else None)
        if not path:
            self.set_status("还没有照片可点评")
            return
        override = master_agent.SCENE_UI.get(self.master_scene_var.get(), "auto")
        self._set_busy(True)
        self.set_status(f"大师智能体：点评 {os.path.basename(path)}…")

        def work():
            res = None
            err = None
            try:
                res = master_agent.critique(
                    path, override=override if override != "auto" else None)
                rp = os.path.join(OUT, time.strftime("master_report_%Y%m%d_%H%M%S.txt"))
                master_agent.save_report(res, rp)
                res["report_path"] = rp
                res["source"] = path
                res["graded"] = None
            except Exception as e:
                err = str(e)

            def done():
                self._set_busy(False)
                if err:
                    self.set_status(f"点评失败: {err[:120]}")
                else:
                    self.master_result = res
                    self._update_master_panel(res)
                    self.set_status(
                        f"点评完成：{res.get('scene_name')} {res.get('grade')} "
                        f"{res.get('total', 0):.0f}分 → {os.path.basename(path)}")
                    self.show_master_result(res)
            self.root.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    def on_master_guide(self):
        if master_agent is None:
            return
        win = tk.Toplevel(self.root)
        win.title("大师心法 / 参数说明")
        win.configure(bg="#161616")
        win.geometry("760x640")
        win.transient(self.root)
        txt = tk.Text(win, bg="#202020", fg="#e8e8e8", wrap="word", relief="flat",
                      font=("DejaVu Sans", 10), padx=10, pady=8)
        sb = tk.Scrollbar(win, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        lines = []
        rec = self.last_recipe
        if rec:
            lines.append(f"【当前场景方案：{rec['scene_name']}】")
            lines.append(master_agent.fmt_settings(rec["settings"]))
            for n in rec.get("notes", []):
                lines.append("  · " + n)
            lines.append("")
        lines.append("【摄影大师心法】")
        for key, mk in master_agent.MASTERS.items():
            lines.append(f"■ {mk['name']}（{mk['school']}）")
            lines.append("   " + mk["lesson"])
            lines.append("   “" + mk["quote"] + "”")
            lines.append("")
        lines.append("【场景要点】")
        for k, lesson in master_agent.SCENE_LESSON.items():
            if k == "auto":
                continue
            lines.append(f"· {master_agent.SCENES.get(k, k)}：{lesson}")
        lines.append("")
        lines.append("【快捷键】F8 大师拍摄 · F7 应用大师参数 · F6 点评上一张")
        txt.insert("1.0", "\n".join(lines))
        txt.configure(state="disabled")
        tk.Button(win, text="关闭", command=win.destroy).pack(side="bottom", pady=6)

    # ---------- startup / camera info ----------
    def _startup(self):
        try:
            load_face_cascades()
        except Exception:
            pass
        self.root.after(0, self.set_status, "正在读取相机参数…")
        try:
            run_cmd(["gphoto2", "--set-config", "datetime=now"], timeout=15)
        except Exception:
            pass
        info, cfg = {}, {}
        try:
            info, cfg = read_camera_info()
        except Exception:
            pass
        if info:
            self.cam_state = info
            self.camcfg = cfg
            self.root.after(0, self._apply_info_to_ui, info, True)
        with self.cam_lock:
            self.stream.start()
        self.root.after(0, self.set_status, "实时取景已启动" if info else "相机未连接，等待相机…")

    def _apply_info_to_ui(self, info, save=False):
        self.cam_state = info
        self._render_cam_status()
        mapping = {
            "/main/imgsettings/iso": info.get("iso"),
            "/main/capturesettings/aperture": info.get("aperture"),
            "/main/capturesettings/exposurecompensation": info.get("ec"),
            "/main/capturesettings/focusmode": info.get("focusmode"),
            "/main/imgsettings/whitebalance": info.get("whitebalance"),
        }
        for path, val in mapping.items():
            if val and path in self.vars:
                self.vars[path].set(val)
        more_map = {
            "mode": info.get("mode"), "shutter": info.get("shutter"),
            "metering": info.get("metering"), "format": info.get("format"),
            "drive": info.get("drive"), "style": info.get("style"),
        }
        for k, v in more_map.items():
            if v:
                self.more_state[k] = v
        if save:
            self.save_prefs()

    def _render_cam_status(self):
        s = self.cam_state
        if not s:
            self.cam_label.configure(text="相机状态：未连接", fg="#f88")
            return
        b = s.get("battery")
        shots = s.get("shots")
        free = s.get("free_gb")
        sh = s.get("shutter") or "?"
        ap = s.get("aperture") or "?"
        lens = s.get("lens") or ""
        bt = f"{b}%" if b is not None else "?"
        st = f"{shots} 张" if shots is not None else "?"
        ft = f"CF {free:.1f}GB" if free is not None else ""
        text = f"电量 {bt} | 可拍 {st} | {ft} | 快门 {sh} | f/{ap} | {lens}"
        fg = "#9cf"
        if b is not None and b <= 20:
            fg = "#f90"
        if b is not None and b <= 10:
            fg = "#f55"
        if shots == 0:
            fg = "#f55"
        self.cam_label.configure(text=text, fg=fg)

    # ---------- camera job runner ----------
    def run_camera_job(self, fn):
        with self.cam_lock:
            self.stream.stop()
            try:
                res = fn()
            finally:
                try:
                    info, cfg = read_camera_info()
                    self.cam_state = info
                    self.camcfg = cfg
                    self.root.after(0, self._apply_info_to_ui, info, False)
                except Exception:
                    pass
                try:
                    self.stream.start()
                except Exception:
                    pass
            return res

    def camera_op(self, status_msg, fn, success_msg=None, done_cb=None):
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        self._set_busy(True)
        self.set_status(status_msg)

        def work():
            msg = success_msg or ""
            try:
                res = self.run_camera_job(fn)
                if isinstance(res, str):
                    msg = res
                elif not msg:
                    msg = "完成"
            except Exception as e:
                msg = f"失败: {str(e)[:120]}"
            self.root.after(0, self._op_done, msg, done_cb)

        threading.Thread(target=work, daemon=True).start()

    def _op_done(self, msg, done_cb=None):
        self._set_busy(False)
        self.set_status(msg)
        if done_cb:
            try:
                done_cb()
            except Exception:
                pass

    # ---------- settings ----------
    def on_set(self, cfg_key, value, label):
        def fn():
            rc, out = run_cmd(["gphoto2", "--set-config", f"{cfg_key}={value}"], timeout=25)
            if rc == 0:
                self.save_prefs()
                return f"已设置 {label} = {value}"
            lines = [x.strip() for x in out.strip().splitlines() if x.strip()]
            err = lines[-1] if lines else "未知错误"
            return f"设置 {label} 失败: {err[:100]}"
        self.camera_op(f"正在设置 {label}={value}…", fn)

    def on_af(self):
        def fn():
            rc, out = run_cmd(["gphoto2", "--set-config", "autofocusdrive=1"], timeout=30)
            return "已自动对焦" if rc == 0 else f"对焦失败: {out.strip()[:100]}"
        self.camera_op("正在自动对焦…", fn)

    def open_more_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("更多相机参数")
        win.configure(bg="#202020")
        win.geometry("430x460")
        win.transient(self.root)
        win.resizable(False, False)
        tks = {}
        tk.Label(win, text="更多相机参数", bg="#202020", fg="white",
                 font=("DejaVu Sans", 12, "bold")).pack(pady=(10, 8))

        def add_opt(label, key, values):
            row = tk.Frame(win, bg="#202020")
            row.pack(fill="x", padx=20, pady=4)
            tk.Label(row, text=label, bg="#202020", fg="#bbb", width=10, anchor="w").pack(side="left")
            var = tk.StringVar(value=self.more_state.get(key, values[0]))
            menu = tk.OptionMenu(row, var, *values)
            menu.configure(width=16, bg="#333", fg="white", highlightthickness=0, relief="flat")
            menu["menu"].configure(bg="#333", fg="white", activebackground="#2d7ef7")
            menu.pack(side="right", fill="x", expand=True)
            tks[key] = var

        add_opt("拍摄模式", "mode", MODE_CHOICES)
        add_opt("快门速度", "shutter", SHUTTER_CHOICES)
        add_opt("测光模式", "metering", METER_CHOICES)
        add_opt("画质格式", "format", FORMAT_CHOICES)
        add_opt("驱动模式", "drive", DRIVE_CHOICES)
        add_opt("照片风格", "style", STYLE_CHOICES)

        row = tk.Frame(win, bg="#202020")
        row.pack(fill="x", padx=20, pady=(10, 4))
        tk.Label(row, text="输出目录", bg="#202020", fg="#bbb", width=10, anchor="w").pack(side="left")
        out_var = tk.StringVar(value=self.outdir_var.get())
        tk.Entry(row, textvariable=out_var, width=24, bg="#333", fg="white",
                 insertbackground="white").pack(side="left", fill="x", expand=True)
        def pick_dir():
            d = filedialog.askdirectory(initialdir=out_var.get() or OUT)
            if d:
                out_var.set(d)
        tk.Button(row, text="…", width=3, command=pick_dir).pack(side="right", padx=(4, 0))

        def on_apply():
            global OUT
            vals = {k: v.get() for k, v in tks.items()}
            new_out = out_var.get().strip() or OUT
            win.destroy()
            try:
                os.makedirs(new_out, exist_ok=True)
            except Exception:
                self.set_status("输出目录不可用")
                return
            OUT = new_out
            self.outdir_var.set(new_out)
            self.more_state.update(vals)
            self.save_prefs()

            def fn():
                pairs = [("/main/capturesettings/autoexposuremode", vals["mode"])]
                if vals["shutter"] != "auto":
                    pairs.append(("/main/capturesettings/shutterspeed", vals["shutter"]))
                pairs += [
                    ("/main/capturesettings/meteringmode", vals["metering"]),
                    ("/main/imgsettings/imageformat", vals["format"]),
                    ("/main/capturesettings/drivemode", vals["drive"]),
                    ("/main/capturesettings/picturestyle", vals["style"]),
                ]
                errs = []
                for k, v in pairs:
                    rc, out = run_cmd(["gphoto2", "--set-config", f"{k}={v}"], timeout=25)
                    if rc != 0:
                        errs.append(f"{k.split('/')[-1]}={v}")
                if errs:
                    return "部分设置失败: " + ", ".join(errs)
                return f"已应用更多参数（{vals['mode']}，{vals['metering']}，{vals['format']}）"
            self.camera_op("正在应用更多参数…", fn)

        def on_bracket():
            win.destroy()
            self.on_bracket()

        tk.Button(win, text="B门长曝光（超过 30 秒）…",
                  command=lambda: (win.destroy(), self.open_bulb_dialog())).pack(
                      fill="x", padx=20, pady=(6, 0))
        btns = tk.Frame(win, bg="#202020")
        btns.pack(fill="x", padx=20, pady=14)
        tk.Button(btns, text="应用", bg="#2d7ef7", fg="white", font=("DejaVu Sans", 10, "bold"),
                  command=on_apply).pack(side="left", fill="x", expand=True, padx=(0, 4))
        tk.Button(btns, text="拍包围曝光 ±1EV", command=on_bracket).pack(side="left", fill="x", expand=True, padx=4)
        tk.Button(btns, text="取消", command=win.destroy).pack(side="left", fill="x", expand=True, padx=(4, 0))

    def on_bracket(self):
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        base_str = self.vars.get("/main/capturesettings/exposurecompensation", tk.StringVar(value="0")).get()
        try:
            base = float(base_str)
        except Exception:
            base = 0.0

        def nearest_ec(v):
            cand = min(EC_CHOICES, key=lambda x: abs(float(x) - v))
            return cand

        def fn():
            vals = [nearest_ec(base - 1), nearest_ec(base), nearest_ec(base + 1)]
            saved = self.cam_state.get("ec") or base_str
            files = []
            for v in vals:
                run_cmd(["gphoto2", "--set-config", f"/main/capturesettings/exposurecompensation={v}"], timeout=25)
                f = self._capture_file()
                files.append(f)
            run_cmd(["gphoto2", "--set-config", f"/main/capturesettings/exposurecompensation={saved}"], timeout=25)
            return "包围曝光完成: " + ", ".join(os.path.basename(x) for x in files)
        self.camera_op("正在拍摄包围曝光（-1/0/+1 EV）…", fn)

    def open_bulb_dialog(self):
        secs = simpledialog.askinteger("B门长曝光", "曝光时间（秒，1–3600）：",
                                       initialvalue=max(1, min(3600, self.bulb_secs)),
                                       minvalue=1, maxvalue=3600, parent=self.root)
        if secs is None:
            return
        self.bulb_secs = int(secs)
        self.save_prefs()
        self.on_bulb_capture(int(secs))

    def on_bulb_capture(self, secs):
        if self.interval_active:
            self.set_status("定时拍照进行中，请先停止定时")
            return
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        prev_mode = self.more_state.get("mode", "AV") or "AV"
        if str(prev_mode).lower() == "bulb":
            prev_mode = "AV"

        def fn():
            global OUT
            os.makedirs(OUT, exist_ok=True)
            run_cmd(["gphoto2", "--set-config",
                     "/main/capturesettings/autoexposuremode=Bulb"], timeout=25)
            run_cmd(["gphoto2", "--set-config", "autofocusdrive=1"], timeout=30)
            time.sleep(0.5)
            before = set(glob.glob(os.path.join(OUT, "IMG_*.JPG")))
            cmd = ["gphoto2", "--bulb", str(int(secs)),
                   "--capture-image-and-download", "--keep",
                   "--filename", "%f.JPG"]
            p = subprocess.Popen(cmd, cwd=OUT, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT)
            t0 = time.monotonic()
            try:
                while p.poll() is None:
                    if self.stopping:
                        p.terminate()
                        break
                    rem = max(0, int(math.ceil(secs - (time.monotonic() - t0))))
                    self.root.after(0, self.set_status, f"B门曝光中… 剩余 {rem} 秒")
                    time.sleep(0.4)
                out, _ = p.communicate(timeout=30)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
                raise RuntimeError("B门拍摄超时或中断")
            out = (out or b"").decode("utf-8", "ignore")
            after = set(glob.glob(os.path.join(OUT, "IMG_*.JPG")))
            new = after - before
            if not new:
                lines = [x.strip() for x in out.strip().splitlines() if x.strip()]
                raise RuntimeError("B门拍照失败: " + (lines[-1] if lines else "无输出")[:100])
            f = max(new, key=os.path.getmtime)
            return f"B门 {int(secs)} 秒已保存 {os.path.basename(f)} | {quality_text(f)}"

        def wrapped():
            try:
                return fn()
            finally:
                run_cmd(["gphoto2", "--set-config",
                         f"/main/capturesettings/autoexposuremode={prev_mode}"], timeout=25)
                if str(prev_mode).lower() == "manual":
                    sh = self.more_state.get("shutter", "auto")
                    if sh and sh != "auto":
                        run_cmd(["gphoto2", "--set-config",
                                 f"/main/capturesettings/shutterspeed={sh}"], timeout=25)
        self.camera_op(f"准备 B 门曝光（{int(secs)} 秒）…", wrapped)

    # ---------- capture / quality ----------
    def _capture_file(self):
        global OUT
        os.makedirs(OUT, exist_ok=True)
        if str(self.cam_state.get("mode") or "").lower() == "bulb":
            run_cmd(["gphoto2", "--set-config",
                     "/main/capturesettings/autoexposuremode=AV"], timeout=25)
            self.cam_state["mode"] = "AV"
        last_err = ""
        for attempt in (1, 2):
            before = set(glob.glob(os.path.join(OUT, "IMG_*.JPG")))
            run_cmd(["gphoto2", "--set-config", "autofocusdrive=1"], timeout=30)
            time.sleep(0.9)
            rc, out = run_cmd(["gphoto2", "--capture-image-and-download", "--keep",
                               "--filename", "%f.JPG"], timeout=90, cwd=OUT)
            after = set(glob.glob(os.path.join(OUT, "IMG_*.JPG")))
            new = after - before
            if new:
                return max(new, key=os.path.getmtime)
            lines = [x.strip() for x in out.strip().splitlines() if x.strip()]
            last_err = lines[-1] if lines else "无输出"
            time.sleep(1.0)
        raise RuntimeError(f"拍照失败: {last_err[:100]}")

    def on_capture(self):
        def fn():
            f = self._capture_file()
            q = quality_text(f)
            return f"已保存 {os.path.basename(f)} | {q}"
        self.camera_op("正在拍照并保存…", fn)

    def on_delayed_capture(self):
        if self.interval_active:
            self.set_status("定时拍照进行中，请先停止定时")
            return
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        secs = int(self.vars["delay"].get().split()[0])
        self._set_busy(True)
        self.set_status(f"延时拍照：{secs} 秒后拍摄…")

        def work():
            for rem in range(secs, 0, -1):
                if self.stopping:
                    return
                self.root.after(0, self.set_status, f"延时拍照：{rem} 秒后拍摄…")
                time.sleep(1)
            try:
                f = self.run_camera_job(self._capture_file)
                msg = f"延时拍照已保存 {os.path.basename(f)} | {quality_text(f)}"
            except Exception as e:
                msg = f"延时拍照失败: {str(e)[:100]}"
            if not self.stopping:
                self.root.after(0, self._op_done, msg)
        threading.Thread(target=work, daemon=True).start()

    # ---------- interval ----------
    def toggle_interval(self):
        if self.interval_active:
            if self.interval_stop is not None:
                self.interval_stop.set()
            self.set_status("正在停止定时拍照…")
            return
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        interval = INTERVALS[self.vars["interval"].get()]
        count = COUNTS[self.vars["count"].get()]
        self.interval_active = True
        self.interval_paused = False
        self.interval_stop = threading.Event()
        self.interval_pause = threading.Event()
        stop_ev = self.interval_stop
        pause_ev = self.interval_pause
        files = []
        self.last_interval_files = []
        self._set_busy(True)
        self.interval_btn.configure(text="停止定时", state="normal")
        self.pause_btn.configure(text="暂停", state="normal")
        self.set_status("定时拍照已开始…")

        def work():
            n = 0
            fails = 0
            while not stop_ev.is_set():
                n += 1
                shot_start = time.monotonic()
                try:
                    f = self.run_camera_job(self._capture_file)
                    files.append(f)
                    self.last_interval_files = list(files)
                    fails = 0
                    msg = f"定时 #{n} 已保存 {os.path.basename(f)} | {quality_text(f)}"
                except Exception as e:
                    fails += 1
                    msg = f"定时 #{n} 失败: {str(e)[:80]}"
                if self.stopping:
                    return
                self.root.after(0, self.set_status, msg)
                if fails >= 3:
                    self.root.after(0, self.set_status, "连续失败 3 次，定时拍照已停止")
                    break
                if count and n >= count:
                    break
                batt = self.cam_state.get("battery")
                shots = self.cam_state.get("shots")
                if (batt is not None and batt <= 10) or shots == 0:
                    self.root.after(0, self.set_status, "电量过低或卡已满，定时拍照已停止")
                    break
                wait = max(0.5, interval - (time.monotonic() - shot_start))
                next_ts = time.monotonic() + wait
                last_count = -1
                while not stop_ev.is_set():
                    if pause_ev.is_set():
                        time.sleep(0.2)
                        next_ts += 0.2
                        continue
                    rem = next_ts - time.monotonic()
                    if rem <= 0:
                        break
                    if int(rem) != last_count:
                        last_count = int(rem)
                        self.root.after(0, self.set_status,
                                        f"已拍 {len(files)} 张，下一张 {math.ceil(rem)} 秒后…")
                    time.sleep(min(0.2, rem))
            if not self.stopping:
                self.root.after(0, self._interval_done, n, len(files))
        self.interval_thread = threading.Thread(target=work, daemon=True)
        self.interval_thread.start()

    def toggle_pause(self):
        if not self.interval_active or self.interval_pause is None:
            return
        if self.interval_pause.is_set():
            self.interval_pause.clear()
            self.interval_paused = False
            self.pause_btn.configure(text="暂停")
            self.set_status("定时拍照继续…")
        else:
            self.interval_pause.set()
            self.interval_paused = True
            self.pause_btn.configure(text="继续")
            self.set_status("定时拍照已暂停")

    def _interval_done(self, n, saved):
        self.interval_active = False
        self.interval_paused = False
        self.interval_stop = None
        self.interval_pause = None
        self.interval_btn.configure(text="开始定时")
        self.pause_btn.configure(text="暂停", state="disabled")
        self._set_busy(False)
        self.set_status(f"定时拍照结束：共 {n} 张（成功 {saved} 张）")

    def on_make_video(self):
        files = [f for f in self.last_interval_files if os.path.exists(f)]
        if len(files) < 2:
            self.set_status("还没有足够的定时照片可合成视频")
            return
        self.set_status(f"正在合成延时视频（{len(files)} 张）…")

        def work():
            listfile = os.path.join("/tmp", f"tl_{os.getpid()}_{int(time.time())}.txt")
            try:
                with open(listfile, "w", encoding="utf-8") as f:
                    for p in files:
                        ep = p.replace("'", "'\\''")
                        f.write(f"file '{ep}'\n")
                        f.write("duration 0.12\n")
                    ep = files[-1].replace("'", "'\\''")
                    f.write(f"file '{ep}'\n")
                outp = os.path.join(OUT, time.strftime("timelapse_%Y%m%d_%H%M%S.mp4"))
                rc, out = run_cmd(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                                   "-f", "concat", "-safe", "0", "-i", listfile,
                                   "-vf", "scale=1920:-2,format=yuv420p", "-r", "10",
                                   "-c:v", "libx264", "-preset", "veryfast", outp], timeout=300)
                if rc == 0 and os.path.exists(outp):
                    msg = f"延时视频已保存 {os.path.basename(outp)}"
                else:
                    msg = f"视频合成失败: {out.strip()[-100:] or rc}"
            except Exception as e:
                msg = f"视频合成失败: {str(e)[:100]}"
            finally:
                try:
                    os.remove(listfile)
                except Exception:
                    pass
            self.root.after(0, self.set_status, msg)
        threading.Thread(target=work, daemon=True).start()

    # ---------- ID photo ----------
    def guide_norm(self):
        spec = ID_SPECS.get(self.vars["id_spec"].get())
        if not spec:
            return None
        tw, th = spec
        h_px = 0.90 * H
        w_px = h_px * tw / th
        if w_px > 0.9 * W:
            w_px = 0.9 * W
            h_px = w_px * th / tw
        x0 = (W - w_px) / 2.0
        y0 = (H - h_px) / 2.0
        return (x0 / W, y0 / H, (x0 + w_px) / W, (y0 + h_px) / H)

    def draw_guide(self, im):
        norm = self.guide_norm()
        if not norm:
            return im
        w, h = im.size
        x0 = int(norm[0] * w); y0 = int(norm[1] * h)
        x1 = int(norm[2] * w); y1 = int(norm[3] * h)
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        dim = (0, 0, 0, 115)
        d.rectangle([0, 0, w, y0], fill=dim)
        d.rectangle([0, y1, w, h], fill=dim)
        d.rectangle([0, y0, x0, y1], fill=dim)
        d.rectangle([x1, y0, w, y1], fill=dim)
        d.rectangle([x0, y0, x1, y1], outline=(255, 215, 0, 255), width=3)
        cw = x1 - x0; ch = y1 - y0
        d.ellipse([x0 + int(cw * 0.25), y0 + int(ch * 0.05),
                   x0 + int(cw * 0.75), y0 + int(ch * 0.56)],
                  outline=(255, 215, 0, 190), width=2)
        ey = y0 + int(ch * 0.36)
        d.line([x0, ey, x1, ey], fill=(255, 215, 0, 160), width=1)
        return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")

    def _maybe_detect_face(self, im, now):
        if self.vars["id_spec"].get() == "关闭" or not self.auto_face_var.get():
            self.face_res = None
            return
        if self.face_busy or now - self.face_last < 0.6:
            return
        if cv2 is None or not load_face_cascades():
            return
        self.face_last = now
        self.face_busy = True
        w, h = im.size
        snap = im.copy()

        def work():
            try:
                f = detect_face(snap, fast=True)
                self.face_res = None if not f else (f[0] / w, f[1] / h, f[2] / w, f[3] / h)
            finally:
                self.face_busy = False
        threading.Thread(target=work, daemon=True).start()

    def _draw_face_box(self, im):
        fr = self.face_res
        if not fr:
            return im
        try:
            w, h = im.size
            x, y, bw, bh = fr
            x0 = int(x * w); y0 = int(y * h)
            x1 = int((x + bw) * w); y1 = int((y + bh) * h)
            d = ImageDraw.Draw(im)
            d.rectangle([x0, y0, x1, y1], outline=(0, 255, 90), width=3)
            d.rectangle([x0, max(0, y0 - 16), x0 + 44, y0], fill=(0, 80, 30))
            d.text((x0 + 4, max(0, y0 - 15)), "face", fill=(255, 255, 255))
            return im
        except Exception:
            return im

    def draw_histogram(self, im):
        try:
            g = im.convert("L")
            hist = g.histogram()
            total = max(1, sum(hist))
            # use sqrt scale
            mx = math.sqrt(max(hist) or 1)
            x0, y0, x1, y1 = im.width - 230, 10, im.width - 10, 90
            ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            d.rectangle([x0, y0, x1, y1], fill=(0, 0, 0, 145), outline=(210, 210, 210, 190))
            pts = []
            n = len(hist)
            for i, h in enumerate(hist):
                x = x0 + 8 + (i / (n - 1)) * (x1 - x0 - 16)
                y = y1 - 5 - (math.sqrt(h) / mx) * (y1 - y0 - 12)
                pts.append((x, y))
            d.line(pts, fill=(120, 255, 140, 235), width=1)
            clip = sum(hist[250:]) / total
            if clip > 0.005:
                d.rectangle([x1 - 46, y0 + 4, x1 - 4, y0 + 16], fill=(255, 60, 60, 200))
            return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
        except Exception:
            return im

    def on_id_spec_change(self, value):
        if ID_SPECS.get(value):
            self.set_status(f"证件照：{value}，人物对准黄框后点“拍证件照”")
        else:
            self.set_status("证件照参考框已关闭")
        self.save_prefs()

    def on_id_capture(self):
        spec_name = self.vars["id_spec"].get()
        spec = ID_SPECS.get(spec_name)
        if not spec:
            self.set_status("请先选择证件照规格（一寸/二寸/小二寸）")
            return
        bg_name = self.vars["id_bg"].get()
        bg_rgb = ID_BG.get(bg_name)
        norm = self.guide_norm()
        auto_face = bool(self.auto_face_var.get())

        def fn():
            f = self._capture_file()
            im = Image.open(f); im.load()
            im = im.convert("RGB")
            w, h = im.size
            face = detect_face(im) if auto_face else None
            box = id_crop_box((w, h), face, spec) if face else None
            used_face = box is not None
            if not box:
                box = (int(norm[0] * w), int(norm[1] * h),
                       int(norm[2] * w), int(norm[3] * h))
            crop = im.crop(box)
            tw, th = spec
            if bg_rgb is not None:
                scale = min(1.0, 900.0 / max(crop.size))
                if scale < 0.999:
                    work = crop.resize((max(1, int(crop.width * scale)),
                                        max(1, int(crop.height * scale))), Image.LANCZOS)
                else:
                    work = crop
                hint = None
                if face:
                    fx, fy, fw, fh = face
                    sx = work.width / float(max(1, box[2] - box[0]))
                    sy = work.height / float(max(1, box[3] - box[1]))
                    hint = ((fx - box[0]) * sx, (fy - box[1]) * sy, fw * sx, fh * sy)
                final = replace_background(work, bg_rgb, hint)
                final = final.resize((tw, th), Image.LANCZOS)
            else:
                final = crop.resize((tw, th), Image.LANCZOS)
            ts = time.strftime("%Y%m%d_%H%M%S")
            outp = os.path.join(OUT, f"idphoto_{tw}x{th}_{ts}.jpg")
            final.save(outp, quality=95, dpi=(300, 300))
            sheet_path, copies = make_print_sheet(final, spec, ts)
            q = quality_text(f)
            bg_txt = "" if bg_rgb is None else f"，{bg_name}(实验)"
            if used_face:
                crop_txt = "自动人脸裁剪"
            elif auto_face:
                crop_txt = "未检测到人脸，用参考框"
            else:
                crop_txt = "参考框裁剪"
            return (f"证件照已保存 {os.path.basename(outp)}（{tw}×{th}，{crop_txt}{bg_txt}）"
                    f"｜排版6寸{copies}张 {os.path.basename(sheet_path)}｜{q}")
        self.camera_op(f"正在拍证件照（{spec_name}）…", fn)

    # ---------- gallery / file management ----------
    def _photo_files(self):
        files = []
        for pat in ("IMG_*.JPG", "IMG_*.jpg", "idphoto_*.jpg"):
            files.extend(glob.glob(os.path.join(OUT, pat)))
        return sorted(set(files), key=photo_key)

    def on_browse(self):
        files = self._photo_files()
        if not files:
            self.set_status("还没有照片可回看")
            return
        win = tk.Toplevel(self.root)
        win.title("照片回看")
        win.configure(bg="black")
        win.geometry("980x720")
        win.transient(self.root)
        idx = {"i": len(files) - 1, "photo": None}
        img_label = tk.Label(win, bg="black")
        img_label.pack(side="top", fill="both", expand=True)
        info = tk.Label(win, text="", bg="black", fg="#ddd", font=("DejaVu Sans", 10))
        info.pack(side="top", fill="x")
        bar = tk.Frame(win, bg="#202020")
        bar.pack(side="bottom", fill="x")

        def show():
            if not files:
                info.configure(text="没有照片")
                return
            idx["i"] = max(0, min(idx["i"], len(files) - 1))
            p = files[idx["i"]]
            try:
                im = Image.open(p); im.load()
                im.thumbnail((960, 640), Image.LANCZOS)
                ph = ImageTk.PhotoImage(im)
                img_label.configure(image=ph)
                idx["photo"] = ph
                info.configure(text=f"[{idx['i']+1}/{len(files)}] {os.path.basename(p)}    {Image.open(p).size[0]}×{Image.open(p).size[1]}")
            except Exception as e:
                info.configure(text=f"无法打开 {os.path.basename(p)}: {e}")

        def prev():
            idx["i"] -= 1; show()
        def nxt():
            idx["i"] += 1; show()
        def reload_files():
            files[:] = self._photo_files()
            idx["i"] = min(idx["i"], len(files) - 1)
            show()
        def delete():
            if not files:
                return
            p = files[idx["i"]]
            self._delete_photo_with_dialog(p, on_done=reload_files)
        def open_folder():
            self.open_folder()

        tk.Button(bar, text="◀ 上一张", command=prev).pack(side="left", padx=4, pady=4)
        tk.Button(bar, text="下一张 ▶", command=nxt).pack(side="left", padx=4, pady=4)
        tk.Button(bar, text="删除当前", command=delete).pack(side="left", padx=4, pady=4)
        tk.Button(bar, text="打开文件夹", command=open_folder).pack(side="left", padx=4, pady=4)
        tk.Button(bar, text="关闭", command=win.destroy).pack(side="right", padx=4, pady=4)
        win.bind("<Left>", lambda e: prev())
        win.bind("<Right>", lambda e: nxt())
        show()

    def open_folder(self):
        try:
            os.makedirs(OUT, exist_ok=True)
            subprocess.Popen(["xdg-open", OUT])
        except Exception as e:
            self.set_status(f"打开文件夹失败: {e}")

    def _delete_card_file(self, filename):
        rc, out = run_cmd(["gphoto2", "-L"], timeout=30)
        target = None
        for name, full in parse_card_files(out):
            if name == filename:
                target = full
                break
        if not target:
            return False, "卡上未找到文件"
        rc, out = run_cmd(["gphoto2", "--delete-file", target], timeout=30)
        return rc == 0, out

    def _delete_photo_with_dialog(self, path, on_done=None):
        name = os.path.basename(path)
        ans = messagebox.askyesnocancel("删除照片", f"删除 {name}？\n\n是 = 本地和相机卡都删\n否 = 只删本地\n取消 = 不删")
        if ans is None:
            return
        if not ans:
            # local only
            try:
                os.remove(path)
                msg = f"已删除本地 {name}"
            except Exception as e:
                msg = f"删除失败: {e}"
            self.set_status(msg)
            if on_done:
                on_done()
            return

        def fn():
            local_ok = True
            card_msg = ""
            if os.path.basename(path).startswith("IMG_"):
                ok, out = self._delete_card_file(name)
                card_msg = "，卡已删" if ok else f"，卡删除失败({str(out).strip()[:40]})"
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception as e:
                local_ok = False
                card_msg += f"，本地删除失败({e})"
            if local_ok:
                return f"已删除 {name}{card_msg}"
            return f"删除 {name} 部分失败{card_msg}"
        self.camera_op(f"正在删除 {name}…", fn, done_cb=on_done)

    def on_delete_last(self):
        files = sorted(glob.glob(os.path.join(OUT, "IMG_*.JPG")), key=photo_key)
        if not files:
            self.set_status("没有可删除的照片")
            return
        self._delete_photo_with_dialog(files[-1])

    def on_sync_card(self):
        if self.busy:
            self.set_status("相机忙，请稍候…")
            return
        self.set_status("正在检查相机卡…")

        def list_fn():
            rc, out = run_cmd(["gphoto2", "-L"], timeout=30)
            names = [name for name, _ in parse_card_files(out)]
            local = {os.path.basename(p) for p in glob.glob(os.path.join(OUT, "IMG_*"))}
            missing = [n for n in names if n not in local]
            self.pending_sync = missing
            if not missing:
                return "相机卡上没有新照片"
            return f"发现相机卡上有 {len(missing)} 张本地没有的照片"

        def done_cb():
            missing = self.pending_sync
            if not missing:
                return
            if not messagebox.askyesno("同步卡照片", f"相机卡上有 {len(missing)} 张本地没有的照片，是否全部下载到\n{OUT} ？"):
                self.set_status("已取消同步")
                return

            def dl_fn():
                done = 0
                failed = 0
                last_ui = time.time()
                for name in missing:
                    # find full path from earlier list? construct via list again would be slow; use get-file by index stored? use full path from -L each time expensive.
                    # We stored only names; find folder via one list and map.
                    pass
                rc, out = run_cmd(["gphoto2", "-L"], timeout=30)
                pathmap = {name: full for name, full in parse_card_files(out)}
                for name in missing:
                    full = pathmap.get(name)
                    if not full:
                        failed += 1
                        continue
                    dst = os.path.join(OUT, name)
                    rc, out = run_cmd(["gphoto2", "--get-file", full, "--filename", dst], timeout=90)
                    if rc == 0 and os.path.exists(dst):
                        done += 1
                    else:
                        failed += 1
                    if time.time() - last_ui > 2:
                        last_ui = time.time()
                        self.root.after(0, self.set_status, f"正在下载：{done}/{len(missing)}")
                return f"同步完成：下载 {done} 张，失败 {failed} 张"
            self.camera_op("正在从相机卡下载照片…", dl_fn)

        self.camera_op("正在检查相机卡…", list_fn, done_cb=done_cb)

    # ---------- main loop ----------
    def tick(self):
        if self.stopping:
            return
        with self.stream.lock:
            latest = dict(self.stream.latest)
        if latest["jpg"] is not None:
            if latest["seq"] != self.seq_seen or latest["gen"] != self.seq_gen:
                try:
                    im = Image.open(io.BytesIO(latest["jpg"]))
                    im.load()
                    im = im.convert("RGB")
                    z = self.zoom_value()
                    if z > 1.001:
                        w, h = im.size
                        cw = max(1, int(w / z)); ch = max(1, int(h / z))
                        x0 = (w - cw) // 2; y0 = (h - ch) // 2
                        im = im.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.BILINEAR)
                    nowf = time.monotonic()
                    base_for_master = im.copy()
                    try:
                        self._maybe_detect_face(im, nowf)
                    except Exception:
                        pass
                    try:
                        self._maybe_master_analyze(base_for_master, nowf)
                    except Exception:
                        pass
                    try:
                        im = self.draw_guide(im)
                    except Exception:
                        pass
                    try:
                        im = self._draw_face_box(im)
                    except Exception:
                        pass
                    mr = self.master_result
                    if mr and self.master_live_var.get():
                        try:
                            im = self.draw_master_overlay(im, mr)
                        except Exception:
                            pass
                        if nowf - self.master_ui_ts > 0.4:
                            self.master_ui_ts = nowf
                            self._update_master_panel(mr)
                    elif self.master_grid_var.get():
                        try:
                            im = self.draw_master_overlay(im, {}, grid_only=True)
                        except Exception:
                            pass
                    try:
                        if self.hist_var.get():
                            im = self.draw_histogram(im)
                    except Exception:
                        pass
                    photo = ImageTk.PhotoImage(im)
                    self.img_label.configure(image=photo)
                    self.photo = photo
                    self.seq_seen = latest["seq"]
                    self.seq_gen = latest["gen"]
                    self.frames += 1
                    self.frame_times.append(nowf)
                    cutoff = nowf - 2.0
                    while self.frame_times and self.frame_times[0] < cutoff:
                        self.frame_times.pop(0)
                    self.last_lat = max(0.0, nowf - latest["ts"])
                except Exception:
                    pass
        now = time.monotonic()
        if (not self.busy and not self.stopping and not self.reconnecting and
                self.stream.proc is not None and self.stream.proc.poll() is not None and
                now - self.last_reconnect > 4.0):
            self.last_reconnect = now
            self.reconnecting = True
            self.set_status("相机未连接或已断电，正在等待相机…")

            def reconnect():
                try:
                    with self.cam_lock:
                        self.stream.start()
                finally:
                    self.reconnecting = False
            threading.Thread(target=reconnect, daemon=True).start()
        if now - self.last_ui > 0.5:
            ft = self.frame_times
            if len(ft) >= 2 and ft[-1] > ft[0]:
                fps = (len(ft) - 1) / max(0.001, ft[-1] - ft[0])
            else:
                fps = 0.0
            state = "相机占用中…" if self.busy else f"帧率 {fps:.1f} fps   显示延迟 {self.last_lat*1000:.0f} ms"
            self.fps_label.configure(text=state)
            self.last_ui = now
            if now - self.last_log > 5.0:
                self.last_log = now
                print(f"[{now - self.t0:6.2f}] fps={fps:.1f} latency={self.last_lat*1000:.0f}ms busy={self.busy}", flush=True)
        self.root.after(4, self.tick)

    def on_close(self):
        if self.stopping:
            return
        self.stopping = True
        if self.interval_stop is not None:
            try:
                self.interval_stop.set()
            except Exception:
                pass
        try:
            self.save_prefs()
        except Exception:
            pass
        try:
            if self.cam_lock.acquire(timeout=8):
                try:
                    self.stream.stop()
                finally:
                    self.cam_lock.release()
            else:
                self.stream.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


if __name__ == "__main__":
    App().root.mainloop()
