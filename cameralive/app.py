# -*- coding: utf-8 -*-
"""主应用：相机实时取景、拍摄、证件照、回看与配置。"""
import glob
import io
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageTk

try:
    import cv2
except Exception:
    cv2 = None

from . import master as master_agent
from .camera import parse_card_files, photo_key, read_camera_info, run_cmd
from .imaging import (
    analyze_photo, detect_face, id_crop_box, load_face_cascades,
    make_print_sheet, quality_text, replace_background,
)
from .capture_mixin import CaptureMixin
from .camera_ui import CameraUIMixin
from .gallery_mixin import GalleryMixin
from .idphoto_mixin import IdPhotoMixin
from .master_ui import MasterUIMixin
from .options import (
    APERTURE_CHOICES, COUNTS, DRIVE_CHOICES, EC_CHOICES, FOCUS_CHOICES,
    FORMAT_CHOICES, H, ID_BG, ID_SPECS, INTERVALS, ISO_CHOICES, METER_CHOICES,
    MODE_CHOICES, SHUTTER_CHOICES, STYLE_CHOICES, WB_CHOICES, W, ZOOM_CHOICES,
)
from .settings_ui import SettingsUIMixin
from .overlays import (
    OverlayCache, build_histogram_layer, cjk_font, draw_face_box, draw_guide,
    draw_histogram, draw_master_overlay,
)
from .paths import (
    APP_DIR, CONFIG_PATH, DEFAULT_CFG, DEFAULT_OUT, MODELS_DIR,
    ensure_runtime_dirs, load_config, save_config,
)
from .stream import Stream
from .theme import (FONT_FAMILY, PALETTE, apply_dark_option_menu, status_color,
                    status_level, style_secondary_button, ui_font)
from .throttle import AdaptiveThrottle, FrameRateController

DIR = APP_DIR
OUT = DEFAULT_OUT


def _env_float(name, default, lo, hi):
    try:
        v = float(os.environ.get(name, default))
    except Exception:
        v = float(default)
    return max(lo, min(hi, v))


def _resolve_setting(env_name, cfg, cfg_key, default, lo, hi):
    raw = os.environ.get(env_name)
    if raw is None or str(raw).strip() == "":
        raw = (cfg or {}).get(cfg_key, default)
    try:
        v = float(raw)
    except Exception:
        v = float(default)
    return max(lo, min(hi, v))


PREVIEW_FPS = _env_float("CAMERA_LIVE_PREVIEW_FPS", 16, 5, 30)
AI_MIN_INTERVAL = _env_float("CAMERA_LIVE_AI_MIN_INTERVAL", 1.0, 0.4, 10)
AI_MAX_INTERVAL = _env_float("CAMERA_LIVE_AI_MAX_INTERVAL", 2.5, 1.0, 15)

class App(CameraUIMixin, CaptureMixin, IdPhotoMixin, GalleryMixin, SettingsUIMixin, MasterUIMixin):
    def __init__(self):
        self.cfg = load_config()
        self.outdir = self.cfg.get("outdir", DEFAULT_OUT)
        ensure_runtime_dirs(self.outdir)

        self.root = tk.Tk()
        self.root.title("相机实时取景（实时）")
        self.root.configure(bg="#0b0d10")
        self.root.geometry("1324x770+55+40")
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
        self.outdir_var = tk.StringVar(value=self.outdir)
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
        self.master_result_version = 0
        active_fps = _resolve_setting("CAMERA_LIVE_ACTIVE_FPS", self.cfg,
                                      "preview_active_fps", 20, 5, 30)
        idle_fps = _resolve_setting("CAMERA_LIVE_IDLE_FPS", self.cfg,
                                    "preview_idle_fps", 7, 3, 30)
        ai_min = _resolve_setting("CAMERA_LIVE_AI_MIN_INTERVAL", self.cfg,
                                  "ai_min_interval", AI_MIN_INTERVAL, 0.4, 10)
        ai_max = _resolve_setting("CAMERA_LIVE_AI_MAX_INTERVAL", self.cfg,
                                  "ai_max_interval", AI_MAX_INTERVAL, 1.0, 15)
        if ai_max < ai_min:
            ai_max = ai_min
        self.pacing = FrameRateController(active_fps, idle_fps, boost_seconds=3.0)
        self.throttle = AdaptiveThrottle(min_interval=ai_min,
                                          max_interval=ai_max, target=0.24)
        self.overlay_cache = OverlayCache()
        self.grid_overlay_cache = OverlayCache()
        self.hist_overlay_cache = OverlayCache()
        self._combined_overlay_key = None
        self._combined_overlay_layer = None
        self._hist_ts = 0.0
        self._last_render = 0.0
        self._last_ai_sig = None
        self._last_ai_done = 0.0

        root = self.root
        left = tk.Frame(root, bg="black")
        left.pack(side="left", fill="both")
        self.img_label = tk.Label(left, bg="black", bd=0, highlightthickness=0)
        self.img_label.pack(side="top")
        self.fps_label = tk.Label(left, text="连接中…", bg="#0b0d10", fg="#8b93a1",
                                  height=1, font=(FONT_FAMILY, 10))
        self.fps_label.pack(side="bottom", fill="x", pady=(4, 0))
        self.cam_label = tk.Label(left, text="相机状态：读取中…", bg="#0b0d10", fg="#74c0fc",
                                  height=1, font=(FONT_FAMILY, 10))
        self.cam_label.pack(side="bottom", fill="x")

        panel_outer = tk.Frame(root, bg="#1f2329", width=300)
        panel_outer.pack(side="right", fill="y")
        panel_outer.pack_propagate(False)
        self.panel = panel_outer

        tabbar = tk.Frame(panel_outer, bg="#16191e")
        tabbar.pack(side="top", fill="x")
        self.tab_cam_btn = tk.Button(tabbar, text="📷 相机", relief="flat", bd=0,
                                     bg="#3b82f6", fg="white", height=1,
                                     activebackground="#5b9bff", activeforeground="white",
                                     font=ui_font(10, True), cursor="hand2",
                                     command=lambda: self.switch_tab("cam"))
        self.tab_cam_btn.pack(side="left", fill="x", expand=True, padx=(4, 2), pady=4)
        self.tab_master_btn = tk.Button(tabbar, text="🎓 大师智能体", relief="flat", bd=0,
                                        bg="#2c323b", fg="#dfe4ea", height=1,
                                        activebackground="#3a424e", activeforeground="white",
                                        font=ui_font(10, True), cursor="hand2",
                                        command=lambda: self.switch_tab("master"))
        self.tab_master_btn.pack(side="left", fill="x", expand=True, padx=(2, 4), pady=4)
        self.tab_settings_btn = tk.Button(tabbar, text="⚙", relief="flat", bd=0,
                                          bg="#2c323b", fg="#dfe4ea", width=3,
                                          activebackground="#3a424e", activeforeground="white",
                                          font=ui_font(10), cursor="hand2",
                                          command=self.open_advanced_dialog)
        self.tab_settings_btn.pack(side="right", padx=(0, 4), pady=4)

        status_frame = tk.Frame(panel_outer, bg="#16191e")
        status_frame.pack(side="bottom", fill="x")
        self.status_dot = tk.Label(status_frame, text="●", bg="#16191e", fg="#74c0fc",
                                   font=ui_font(9))
        self.status_dot.pack(side="left", anchor="n", padx=(10, 4), pady=(6, 6))
        self.status = tk.Label(status_frame, text="启动中…", bg="#16191e", fg="#dfe4ea",
                               wraplength=250, justify="left", anchor="w",
                               font=ui_font(9))
        self.status.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=(6, 6))

        self.cam_page = tk.Frame(panel_outer, bg="#1f2329")
        self.master_page = tk.Frame(panel_outer, bg="#1f2329")
        self.cam_page.pack(side="top", fill="both", expand=True)
        panel = self.cam_page
        self._build_camera_page(panel)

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
        root.bind_all("<F10>", lambda e: self.open_advanced_dialog())
        root.bind_all("<ButtonPress>", self.mark_activity, add="+")
        root.bind_all("<KeyPress>", self.mark_activity, add="+")

        threading.Thread(target=self._startup, daemon=True).start()
        self.root.after(4, self.tick)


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
        if hasattr(self, "pacing") and self.pacing is not None:
            cfg["preview_active_fps"] = round(self.pacing.active_fps, 1)
            cfg["preview_idle_fps"] = round(self.pacing.idle_fps, 1)
        if hasattr(self, "throttle") and self.throttle is not None:
            cfg["ai_min_interval"] = round(self.throttle.min_interval, 2)
            cfg["ai_max_interval"] = round(self.throttle.max_interval, 2)
        try:
            save_config(cfg)
        except Exception:
            pass


    def set_status(self, text):
        if hasattr(self, "pacing") and self.pacing is not None:
            self.pacing.mark_activity(time.monotonic())
        level = status_level(text)
        color = status_color(level)
        try:
            self.status.configure(text=str(text), fg=color)
            if hasattr(self, "status_dot"):
                self.status_dot.configure(fg=color)
        except Exception:
            pass


    def _set_busy(self, busy):
        self.busy = busy
        st = "disabled" if busy else "normal"
        for w in self.widgets:
            try:
                w.configure(state=st)
            except Exception:
                pass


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
        fg = "#74c0fc"
        if b is not None and b <= 20:
            fg = "#f90"
        if b is not None and b <= 10:
            fg = "#f55"
        if shots == 0:
            fg = "#f55"
        self.cam_label.configure(text=text, fg=fg)


    def _apply_preview_overlays(self, im, nowf):
        """把大师叠加层与直方图合并成单层缓存，避免每帧多次抠图合成。"""
        mr = self.master_result if self.master_live_var.get() else None
        grid = bool(self.master_grid_var.get())
        layers = []
        mkey = None
        if mr:
            layers.append(self._master_overlay_layer(im.size, mr))
            mkey = ("m", getattr(self, "master_result_version", 0), id(mr))
        elif grid:
            layers.append(self._master_overlay_layer(im.size, {}, grid_only=True))
            mkey = ("g",)
        hkey = None
        if self.hist_var.get():
            bucket = int(nowf * 4)
            hkey = ("h", bucket, im.size)
            hlayer = self.hist_overlay_cache.get_layer(
                hkey, im.size, lambda s: build_histogram_layer(im))
            layers.append(hlayer)
        if not layers:
            self._combined_overlay_key = None
            self._combined_overlay_layer = None
            return im
        ckey = (im.size, mkey, hkey, grid)
        if ckey != self._combined_overlay_key or self._combined_overlay_layer is None:
            layer = layers[0]
            for extra in layers[1:]:
                layer = Image.alpha_composite(layer, extra)
            self._combined_overlay_layer = layer
            self._combined_overlay_key = ckey
        try:
            return Image.alpha_composite(im.convert("RGBA"),
                                         self._combined_overlay_layer).convert("RGB")
        except Exception:
            return im


    def tick(self):
        if self.stopping:
            return
        with self.stream.lock:
            latest = dict(self.stream.latest)
        tick_now = time.monotonic()
        min_interval = self.pacing.interval(tick_now, busy=self.busy)
        if latest["jpg"] is not None and (tick_now - self._last_render) >= min_interval:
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
                    self._last_render = nowf
                    try:
                        self._maybe_detect_face(im, nowf)
                    except Exception:
                        pass
                    try:
                        self._maybe_master_analyze(im, nowf)
                    except Exception:
                        pass
                    try:
                        im = draw_guide(im, self.guide_norm())
                    except Exception:
                        pass
                    try:
                        im = draw_face_box(im, self.face_res)
                    except Exception:
                        pass
                    mr = self.master_result
                    if mr and self.master_live_var.get() and nowf - self.master_ui_ts > 0.4:
                        self.master_ui_ts = nowf
                        self._update_master_panel(mr)
                    try:
                        im = self._apply_preview_overlays(im, nowf)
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

    def mark_activity(self, _event=None):
        if hasattr(self, "pacing") and self.pacing is not None:
            self.pacing.mark_activity(time.monotonic())


if __name__ == "__main__":
    App().root.mainloop()
