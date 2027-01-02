# -*- coding: utf-8 -*-
"""高级设置与运行诊断对话框（F10 / ⚙ 按钮）。"""
import os
import time
import tkinter as tk

from .paths import (
    APP_DIR, CONFIG_PATH, DEFAULT_OUT, LVSTREAM_LOG, MODELS_DIR, STATE_DIR,
)
from .theme import FONT_FAMILY, PALETTE, style_secondary_button, ui_font


class SettingsUIMixin:
    def _diag_snapshot(self):
        ft = getattr(self, "frame_times", []) or []
        fps = 0.0
        if len(ft) >= 2 and ft[-1] > ft[0]:
            fps = (len(ft) - 1) / max(0.001, ft[-1] - ft[0])
        th = getattr(self, "throttle", None)
        pc = getattr(self, "pacing", None)
        return {
            "fps": fps,
            "latency": getattr(self, "last_lat", 0.0) * 1000.0,
            "mode": getattr(pc, "mode", "—"),
            "interval": getattr(th, "interval", 0.0),
            "duration": getattr(th, "last_duration", 0.0) * 1000.0,
            "runs": getattr(th, "runs", 0),
            "cpu": time.process_time(),
            "status": self.status.cget("text") if hasattr(self, "status") else "",
        }

    def open_advanced_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("高级设置与运行诊断")
        win.configure(bg=PALETTE["bg_panel"])
        win.geometry("560x520")
        win.transient(self.root)
        win.resizable(False, False)

        tk.Label(win, text="高级设置与运行诊断", bg=PALETTE["bg_panel"],
                 fg=PALETTE["text"], font=ui_font(13, True)).pack(pady=(12, 2))
        tk.Label(win, text="帧率/分析间隔修改后立即生效，并写入 config.json",
                 bg=PALETTE["bg_panel"], fg=PALETTE["text_dim"],
                 font=ui_font(9)).pack(pady=(0, 8))

        card = tk.Frame(win, bg=PALETTE["bg_card"])
        card.pack(fill="x", padx=18, pady=4)
        vals = {}

        def add_spin(row, label, key, value, lo, hi, step=1, hint=""):
            tk.Label(card, text=label, bg=PALETTE["bg_card"], fg=PALETTE["text_muted"],
                     width=16, anchor="w", font=ui_font(10)).grid(
                         row=row, column=0, sticky="w", padx=(12, 6), pady=5)
            var = tk.DoubleVar(value=float(value))
            sp = tk.Spinbox(card, from_=lo, to=hi, increment=step, textvariable=var,
                            width=8, bg=PALETTE["bg_input"], fg=PALETTE["text"],
                            buttonbackground=PALETTE["bg_input"], relief="flat",
                            highlightthickness=0, font=ui_font(10), justify="center")
            sp.grid(row=row, column=1, sticky="w", pady=5)
            if hint:
                tk.Label(card, text=hint, bg=PALETTE["bg_card"], fg=PALETTE["text_dim"],
                         font=ui_font(9)).grid(row=row, column=2, sticky="w", padx=(8, 10))
            vals[key] = var

        add_spin(0, "活动预览帧率", "active_fps",
                 getattr(self.pacing, "active_fps", 20), 5, 30, 1, "操作/拍摄时 (fps)")
        add_spin(1, "静置预览帧率", "idle_fps",
                 getattr(self.pacing, "idle_fps", 7), 3, 30, 1, "静置省 CPU (fps)")
        add_spin(2, "AI 分析最短间隔", "ai_min",
                 getattr(self.throttle, "min_interval", 1.0), 0.4, 10, 0.1, "秒")
        add_spin(3, "AI 分析最长间隔", "ai_max",
                 getattr(self.throttle, "max_interval", 2.5), 1.0, 15, 0.1, "秒")

        paths_card = tk.Frame(win, bg=PALETTE["bg_card"])
        paths_card.pack(fill="x", padx=18, pady=(8, 4))
        tk.Label(paths_card, text="当前路径（可用环境变量覆盖）",
                 bg=PALETTE["bg_card"], fg=PALETTE["gold"],
                 font=ui_font(10, True), anchor="w").pack(fill="x", padx=12, pady=(8, 2))
        path_rows = [
            ("照片输出", getattr(self, "outdir", DEFAULT_OUT)),
            ("配置文件", CONFIG_PATH),
            ("模型目录", MODELS_DIR),
            ("状态目录", STATE_DIR),
            ("取流日志", LVSTREAM_LOG),
        ]
        for label, value in path_rows:
            row = tk.Frame(paths_card, bg=PALETTE["bg_card"])
            row.pack(fill="x", padx=12, pady=1)
            tk.Label(row, text=label, bg=PALETTE["bg_card"], fg=PALETTE["text_muted"],
                     width=8, anchor="w", font=ui_font(9)).pack(side="left")
            tk.Label(row, text=value, bg=PALETTE["bg_card"], fg=PALETTE["text"],
                     anchor="w", font=(FONT_FAMILY, 9)).pack(side="left", fill="x", expand=True)

        diag_card = tk.Frame(win, bg="#1b2027")
        diag_card.pack(fill="x", padx=18, pady=(8, 4))
        diag_lbl = tk.Label(diag_card, text="", bg="#1b2027", fg=PALETTE["info"],
                            justify="left", anchor="w", font=ui_font(9),
                            padx=10, pady=8)
        diag_lbl.pack(fill="x")

        def refresh_diag():
            if not win.winfo_exists():
                return
            d = self._diag_snapshot()
            diag_lbl.configure(text=(
                f"实时：{d['fps']:.1f} fps · 延迟 {d['latency']:.0f} ms · 渲染档位 {d['mode']}\n"
                f"AI 分析：间隔 {d['interval']:.2f} s · 上次耗时 {d['duration']:.0f} ms "
                f"· 累计 {d['runs']} 次\n"
                f"进程 CPU 时间：{d['cpu']:.1f} s\n"
                f"状态：{d['status']}"))
            win.after(500, refresh_diag)

        def apply_settings():
            try:
                a = max(5.0, min(30.0, float(vals["active_fps"].get())))
                i = max(3.0, min(a, float(vals["idle_fps"].get())))
                lo = max(0.4, min(10.0, float(vals["ai_min"].get())))
                hi = max(lo, min(15.0, float(vals["ai_max"].get())))
            except Exception:
                self.set_status("高级设置：请输入有效数字")
                return
            self.pacing.configure(a, i)
            self.throttle.min_interval = lo
            self.throttle.max_interval = hi
            self.throttle.interval = max(lo, min(hi, self.throttle.interval))
            self.save_prefs()
            self.set_status("高级设置已应用并保存")
            refresh_diag()

        bar = tk.Frame(win, bg=PALETTE["bg_panel"])
        bar.pack(side="bottom", fill="x", padx=18, pady=10)
        b_apply = tk.Button(bar, text="应用并保存", command=apply_settings,
                            bg=PALETTE["accent"], fg="white", relief="flat", bd=0,
                            activebackground=PALETTE["accent_hover"],
                            activeforeground="white", font=ui_font(10, True),
                            cursor="hand2")
        b_apply.pack(side="left", fill="x", expand=True, padx=(0, 4))
        b_open = tk.Button(bar, text="打开配置目录",
                           command=lambda: self._open_dir(os.path.dirname(CONFIG_PATH)))
        style_secondary_button(b_open)
        b_open.pack(side="left", fill="x", expand=True, padx=(0, 4))
        b_close = tk.Button(bar, text="关闭", command=win.destroy)
        style_secondary_button(b_close)
        b_close.pack(side="left", fill="x", expand=True)
        refresh_diag()

    def _open_dir(self, path):
        try:
            import subprocess
            os.makedirs(path, exist_ok=True)
            subprocess.Popen(["xdg-open", path])
        except Exception as e:
            self.set_status(f"打开目录失败: {e}")
