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
from .master_ui import MasterUIMixin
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
from .throttle import AdaptiveThrottle

DIR = APP_DIR
OUT = DEFAULT_OUT
W, H = 1024, 680


def _env_float(name, default, lo, hi):
    try:
        v = float(os.environ.get(name, default))
    except Exception:
        v = float(default)
    return max(lo, min(hi, v))


PREVIEW_FPS = _env_float("CAMERA_LIVE_PREVIEW_FPS", 16, 5, 30)
AI_MIN_INTERVAL = _env_float("CAMERA_LIVE_AI_MIN_INTERVAL", 1.0, 0.4, 10)
AI_MAX_INTERVAL = _env_float("CAMERA_LIVE_AI_MAX_INTERVAL", 2.5, 1.0, 15)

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


class App(MasterUIMixin):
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
        self.throttle = AdaptiveThrottle(min_interval=AI_MIN_INTERVAL,
                                          max_interval=AI_MAX_INTERVAL, target=0.24)
        self.overlay_cache = OverlayCache()
        self.grid_overlay_cache = OverlayCache()
        self.hist_overlay_cache = OverlayCache()
        self._combined_overlay_key = None
        self._combined_overlay_layer = None
        self._hist_ts = 0.0
        self._last_render = 0.0
        self._min_frame_interval = 1.0 / PREVIEW_FPS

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

        tk.Label(panel, text="相机控制", bg="#1f2329", fg="#f1f3f5",
                 font=ui_font(14, True)).pack(pady=(8, 0))
        tk.Label(panel, text="实时取景 · 拍摄控制 · 证件照", bg="#1f2329", fg="#8b93a1",
                 font=ui_font(9)).pack(pady=(0, 6))

        self.capture_btn = tk.Button(panel, text="📷 拍照", height=2,
                                     bg="#3b82f6", fg="white",
                                     activebackground="#5b9bff", activeforeground="white",
                                     font=ui_font(12, True), relief="flat", bd=0,
                                     highlightthickness=0, cursor="hand2",
                                     command=self.on_capture)
        self.capture_btn.pack(fill="x", padx=16, pady=(0, 4))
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
        opt_row = tk.Frame(panel, bg="#1f2329")
        opt_row.pack(fill="x", padx=16, pady=(0, 1))
        self.auto_face_cb = tk.Checkbutton(opt_row, text="自动人脸裁剪", variable=self.auto_face_var,
                                           bg="#1f2329", fg="#aab2bf", selectcolor="#1f2329",
                                           activebackground="#1f2329", activeforeground="white",
                                           command=self.save_prefs)
        self.auto_face_cb.pack(side="left")
        self.hist_cb = tk.Checkbutton(opt_row, text="直方图/过曝", variable=self.hist_var,
                                      bg="#1f2329", fg="#aab2bf", selectcolor="#1f2329",
                                      activebackground="#1f2329", activeforeground="white",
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
        row = tk.Frame(parent, bg="#1f2329")
        row.pack(fill="x", padx=16, pady=1)
        btn = tk.Button(row, text=text, height=1, command=command)
        style_secondary_button(btn)
        btn.pack(side="left", fill="x", expand=True)
        self.widgets.append(btn)
        return btn

    def _button_row(self, parent, items):
        row = tk.Frame(parent, bg="#1f2329")
        row.pack(fill="x", padx=16, pady=1)
        out = []
        for i, (text, cmd) in enumerate(items):
            btn = tk.Button(row, text=text, height=1, command=cmd)
            style_secondary_button(btn)
            btn.pack(side="left", fill="x", expand=True, padx=(0, 4 if i == 0 else 0))
            self.widgets.append(btn)
            out.append(btn)
        return out

    def _full_button(self, parent, text, command):
        btn = tk.Button(parent, text=text, height=1, command=command)
        style_secondary_button(btn)
        btn.pack(fill="x", padx=16, pady=1)
        self.widgets.append(btn)
        return btn

    def _add_menu(self, parent, label, cfg_key, values, default):
        row = tk.Frame(parent, bg="#1f2329")
        row.pack(fill="x", padx=16, pady=1)
        tk.Label(row, text=label, bg="#1f2329", fg="#aab2bf", width=8, anchor="w",
                 font=ui_font(10)).pack(side="left")
        var = tk.StringVar(value=default)
        menu = tk.OptionMenu(row, var, *values,
                             command=lambda v, k=cfg_key, n=label: self.on_set(k, v, n))
        apply_dark_option_menu(menu)
        menu.configure(width=11)
        menu.pack(side="right", fill="x", expand=True)
        self.vars[cfg_key] = var
        self.menus[cfg_key] = menu
        self.widgets.append(menu)

    def _add_choice(self, parent, label, values, default, name, command=None):
        row = tk.Frame(parent, bg="#1f2329")
        row.pack(fill="x", padx=16, pady=1)
        tk.Label(row, text=label, bg="#1f2329", fg="#aab2bf", width=8, anchor="w",
                 font=ui_font(10)).pack(side="left")
        var = tk.StringVar(value=default)
        if command is not None:
            cb = command
        else:
            cb = lambda v, n=name: self.on_choice_change(n, v)
        menu = tk.OptionMenu(row, var, *values, command=cb)
        apply_dark_option_menu(menu)
        menu.configure(width=11)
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
            save_config(cfg)
        except Exception:
            pass

    def set_status(self, text):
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
        fg = "#74c0fc"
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
        win.configure(bg="#1f2329")
        win.geometry("430x460")
        win.transient(self.root)
        win.resizable(False, False)
        tks = {}
        tk.Label(win, text="更多相机参数", bg="#1f2329", fg="white",
                 font=(FONT_FAMILY, 12, "bold")).pack(pady=(10, 8))

        def add_opt(label, key, values):
            row = tk.Frame(win, bg="#1f2329")
            row.pack(fill="x", padx=20, pady=4)
            tk.Label(row, text=label, bg="#1f2329", fg="#aab2bf", width=10, anchor="w").pack(side="left")
            var = tk.StringVar(value=self.more_state.get(key, values[0]))
            menu = tk.OptionMenu(row, var, *values)
            menu.configure(width=16, bg="#2c323b", fg="white", highlightthickness=0, relief="flat")
            menu["menu"].configure(bg="#2c323b", fg="white", activebackground="#3b82f6")
            menu.pack(side="right", fill="x", expand=True)
            tks[key] = var

        add_opt("拍摄模式", "mode", MODE_CHOICES)
        add_opt("快门速度", "shutter", SHUTTER_CHOICES)
        add_opt("测光模式", "metering", METER_CHOICES)
        add_opt("画质格式", "format", FORMAT_CHOICES)
        add_opt("驱动模式", "drive", DRIVE_CHOICES)
        add_opt("照片风格", "style", STYLE_CHOICES)

        row = tk.Frame(win, bg="#1f2329")
        row.pack(fill="x", padx=20, pady=(10, 4))
        tk.Label(row, text="输出目录", bg="#1f2329", fg="#aab2bf", width=10, anchor="w").pack(side="left")
        out_var = tk.StringVar(value=self.outdir_var.get())
        tk.Entry(row, textvariable=out_var, width=24, bg="#2c323b", fg="white",
                 insertbackground="white").pack(side="left", fill="x", expand=True)
        def pick_dir():
            d = filedialog.askdirectory(initialdir=out_var.get() or self.outdir)
            if d:
                out_var.set(d)
        tk.Button(row, text="…", width=3, command=pick_dir).pack(side="right", padx=(4, 0))

        def on_apply():
            vals = {k: v.get() for k, v in tks.items()}
            new_out = out_var.get().strip() or self.outdir
            win.destroy()
            try:
                os.makedirs(new_out, exist_ok=True)
            except Exception:
                self.set_status("输出目录不可用")
                return
            self.outdir = new_out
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
        btns = tk.Frame(win, bg="#1f2329")
        btns.pack(fill="x", padx=20, pady=14)
        tk.Button(btns, text="应用", bg="#3b82f6", fg="white", font=(FONT_FAMILY, 10, "bold"),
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
            os.makedirs(self.outdir, exist_ok=True)
            run_cmd(["gphoto2", "--set-config",
                     "/main/capturesettings/autoexposuremode=Bulb"], timeout=25)
            run_cmd(["gphoto2", "--set-config", "autofocusdrive=1"], timeout=30)
            time.sleep(0.5)
            before = set(glob.glob(os.path.join(self.outdir, "IMG_*.JPG")))
            cmd = ["gphoto2", "--bulb", str(int(secs)),
                   "--capture-image-and-download", "--keep",
                   "--filename", "%f.JPG"]
            p = subprocess.Popen(cmd, cwd=self.outdir, stdout=subprocess.PIPE,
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
            after = set(glob.glob(os.path.join(self.outdir, "IMG_*.JPG")))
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
        os.makedirs(self.outdir, exist_ok=True)
        if str(self.cam_state.get("mode") or "").lower() == "bulb":
            run_cmd(["gphoto2", "--set-config",
                     "/main/capturesettings/autoexposuremode=AV"], timeout=25)
            self.cam_state["mode"] = "AV"
        last_err = ""
        for attempt in (1, 2):
            before = set(glob.glob(os.path.join(self.outdir, "IMG_*.JPG")))
            run_cmd(["gphoto2", "--set-config", "autofocusdrive=1"], timeout=30)
            time.sleep(0.9)
            rc, out = run_cmd(["gphoto2", "--capture-image-and-download", "--keep",
                               "--filename", "%f.JPG"], timeout=90, cwd=self.outdir)
            after = set(glob.glob(os.path.join(self.outdir, "IMG_*.JPG")))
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
                outp = os.path.join(self.outdir, time.strftime("timelapse_%Y%m%d_%H%M%S.mp4"))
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
        return draw_guide(im, self.guide_norm())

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
        snap.thumbnail((640, 640), Image.BILINEAR)

        def work():
            try:
                f = detect_face(snap, fast=True)
                self.face_res = None if not f else (f[0] / w, f[1] / h, f[2] / w, f[3] / h)
            finally:
                self.face_busy = False
        threading.Thread(target=work, daemon=True).start()

    def _draw_face_box(self, im):
        return draw_face_box(im, self.face_res)

    def draw_histogram(self, im):
        return draw_histogram(im)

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
            outp = os.path.join(self.outdir, f"idphoto_{tw}x{th}_{ts}.jpg")
            final.save(outp, quality=95, dpi=(300, 300))
            sheet_path, copies = make_print_sheet(final, spec, ts, self.outdir)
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
            files.extend(glob.glob(os.path.join(self.outdir, pat)))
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
        info = tk.Label(win, text="", bg="black", fg="#dfe4ea", font=(FONT_FAMILY, 10))
        info.pack(side="top", fill="x")
        bar = tk.Frame(win, bg="#1f2329")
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
            os.makedirs(self.outdir, exist_ok=True)
            subprocess.Popen(["xdg-open", self.outdir])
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
        files = sorted(glob.glob(os.path.join(self.outdir, "IMG_*.JPG")), key=photo_key)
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
            local = {os.path.basename(p) for p in glob.glob(os.path.join(self.outdir, "IMG_*"))}
            missing = [n for n in names if n not in local]
            self.pending_sync = missing
            if not missing:
                return "相机卡上没有新照片"
            return f"发现相机卡上有 {len(missing)} 张本地没有的照片"

        def done_cb():
            missing = self.pending_sync
            if not missing:
                return
            if not messagebox.askyesno("同步卡照片", f"相机卡上有 {len(missing)} 张本地没有的照片，是否全部下载到\n{self.outdir} ？"):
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
                    dst = os.path.join(self.outdir, name)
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
        if latest["jpg"] is not None and (time.monotonic() - self._last_render) >= self._min_frame_interval:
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


if __name__ == "__main__":
    App().root.mainloop()
