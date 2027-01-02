# -*- coding: utf-8 -*-
"""相机页界面：参数控件、更多参数对话框、缩放/面板控制。"""
import glob
import os
import tkinter as tk
from tkinter import filedialog, messagebox

from .camera import run_cmd
from .options import (
    APERTURE_CHOICES, COUNTS, DRIVE_CHOICES, EC_CHOICES, FOCUS_CHOICES,
    FORMAT_CHOICES, ID_BG, ID_SPECS, INTERVALS, ISO_CHOICES, METER_CHOICES,
    MODE_CHOICES, SHUTTER_CHOICES, STYLE_CHOICES, WB_CHOICES, ZOOM_CHOICES,
)
from .theme import (FONT_FAMILY, apply_dark_option_menu, style_secondary_button,
                    ui_font)

class CameraUIMixin:
    def _build_camera_page(self, panel):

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


