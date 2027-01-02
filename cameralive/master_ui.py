# -*- coding: utf-8 -*-
"""摄影大师智能体界面逻辑（Tkinter Mixin）。"""
import glob
import io
import os
import threading
import time

import tkinter as tk
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageTk

try:
    import cv2
except Exception:
    cv2 = None

from .camera import photo_key, run_cmd
from .imaging import frame_signature, signature_diff
from .overlays import OverlayCache, build_master_overlay_layer, cjk_font, draw_master_overlay as _draw_master_overlay
from .theme import (FONT_FAMILY, PALETTE, apply_dark_option_menu,
                    status_level, style_secondary_button, ui_font)

try:
    from . import master as master_agent
except Exception:
    master_agent = None


class MasterUIMixin:
    def switch_tab(self, which):
        if which == "cam":
            self.master_page.pack_forget()
            self.cam_page.pack(side="top", fill="both", expand=True)
            self.tab_cam_btn.configure(bg="#3b82f6", fg="white")
            self.tab_master_btn.configure(bg="#2c323b", fg="#dfe4ea")
        else:
            self.cam_page.pack_forget()
            self.master_page.pack(side="top", fill="both", expand=True)
            self.tab_master_btn.configure(bg="#d6b25e", fg="#1a1a1a")
            self.tab_cam_btn.configure(bg="#2c323b", fg="#dfe4ea")

    def _cjk_font(self, size, bold=False):
        return cjk_font(size, bold)

    def _build_master_page(self, page):
        wrap = 268
        head = tk.Frame(page, bg="#1f2329")
        head.pack(fill="x", padx=14, pady=(8, 4))
        tk.Label(head, text="🎓 摄影大师智能体", bg="#1f2329", fg="#e8c676",
                 anchor="w", font=ui_font(14, True)).pack(fill="x")
        tk.Label(head, text="离线实时分析 · 参数方案 · 一键成片", bg="#1f2329",
                 fg="#8b93a1", anchor="w", font=ui_font(9)).pack(fill="x", pady=(1, 0))

        card = tk.Frame(page, bg="#262b33")
        card.pack(fill="x", padx=12, pady=(2, 4))
        row = tk.Frame(card, bg="#262b33")
        row.pack(fill="x", padx=8, pady=6)
        tk.Label(row, text="场景", bg="#262b33", fg="#aab2bf", width=4, anchor="w",
                 font=ui_font(10)).pack(side="left")
        scenes = list(master_agent.SCENES.values()) if master_agent is not None else ["自动识别"]
        cur_scene = self.master_scene_var.get()
        if cur_scene not in scenes:
            cur_scene = scenes[0]
            self.master_scene_var.set(cur_scene)
        menu = tk.OptionMenu(row, self.master_scene_var, *scenes,
                             command=self._on_master_scene_change)
        apply_dark_option_menu(menu, accent="#d6b25e")
        menu.configure(width=14)
        menu.pack(side="right", fill="x", expand=True)
        self.menus["master_scene"] = menu

        opts = tk.Frame(card, bg="#262b33")
        opts.pack(fill="x", padx=6, pady=(0, 6))
        for idx, (text, var) in enumerate((("实时指导", self.master_live_var),
                                           ("构图辅助线", self.master_grid_var),
                                           ("自动调色", self.master_grade_var),
                                           ("HDR 包围", self.master_hdr_var))):
            cb = tk.Checkbutton(opts, text=text, variable=var, bg="#262b33",
                                fg="#c3cad4", selectcolor="#2c323b",
                                activebackground="#262b33", activeforeground="#ffffff",
                                font=ui_font(9), command=self._on_master_toggle)
            cb.grid(row=idx // 2, column=idx % 2, sticky="w", padx=(2, 8), pady=0)

        btn = tk.Button(page, text="✨ 大师拍摄（一键成片）", height=2,
                        bg="#d6b25e", fg="#1a1a1a", activebackground="#e8c676",
                        activeforeground="#111317111", font=ui_font(11, True),
                        relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                        command=self.on_master_capture)
        btn.pack(fill="x", padx=14, pady=(4, 4))
        self.widgets.append(btn)

        row2 = tk.Frame(page, bg="#1f2329")
        row2.pack(fill="x", padx=14, pady=0)
        for text, cmd in (("应用大师参数", self.on_master_apply),
                          ("点评上一张", self.on_master_critique)):
            b = tk.Button(row2, text=text, height=1, command=cmd)
            style_secondary_button(b)
            b.pack(side="left", fill="x", expand=True, padx=(0, 4))
            self.widgets.append(b)
        b = tk.Button(page, text="大师心法 / 参数说明…", height=1,
                      command=self.on_master_guide)
        style_secondary_button(b)
        b.pack(fill="x", padx=14, pady=(4, 6))
        self.widgets.append(b)

        result = tk.Frame(page, bg="#262b33")
        result.pack(fill="both", expand=True, padx=12, pady=(0, 4))
        self.master_scene_lbl = tk.Label(result, text="场景：等待分析…", bg="#262b33",
                                         fg="#74c0fc", anchor="w",
                                         font=ui_font(10, True))
        self.master_scene_lbl.pack(fill="x", padx=10, pady=(8, 0))
        self.master_score_lbl = tk.Label(result, text="综合评分：—", bg="#262b33",
                                         fg="#e8c676", anchor="w",
                                         font=ui_font(11, True))
        self.master_score_lbl.pack(fill="x", padx=10, pady=(0, 4))
        self.master_tips_lbl = tk.Label(result, text="打开实时指导后，大师智能体会在这里实时点评画面。",
                                        bg="#1b2027", fg="#dfe4ea", justify="left",
                                        anchor="nw", wraplength=wrap - 12,
                                        font=ui_font(9), padx=8, pady=8)
        self.master_tips_lbl.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        self.master_quote_lbl = tk.Label(page, text="", bg="#1f2329", fg="#a89a7a",
                                         justify="left", anchor="w", wraplength=wrap,
                                         font=ui_font(9))
        self.master_quote_lbl.pack(fill="x", padx=14, pady=(0, 6))

    def _on_master_scene_change(self, value):
        self._reset_master_state()
        self.save_prefs()
        if value != "自动识别":
            self.set_status(f"大师场景已锁定：{value}")
        else:
            self.set_status("大师场景：自动识别")

    def _on_master_toggle(self):
        self._reset_master_state(clear_result=False)
        self.save_prefs()
        if not self.master_live_var.get():
            self.master_result = None
            try:
                self.master_tips_lbl.configure(text="实时指导已关闭（点上方复选框可重新开启）")
            except Exception:
                pass

    def _reset_master_state(self, clear_result=True):
        if clear_result:
            self.master_result = None
        self.master_last = 0.0
        self.master_result_version = getattr(self, "master_result_version", 0) + 1
        if hasattr(self, "throttle") and self.throttle is not None:
            self.throttle.reset()
        self._last_ai_sig = None
        self._last_ai_done = 0.0
        for name in ("overlay_cache", "grid_overlay_cache"):
            c = getattr(self, name, None)
            if c is not None:
                c.clear()

    def _maybe_master_analyze(self, im, now):
        if master_agent is None or not self.master_live_var.get():
            return
        # 画面变化检测：画面稳定时跳过重复分析，场景明显变化时立即重新分析
        sig = frame_signature(im)
        diff = signature_diff(getattr(self, "_last_ai_sig", None), sig)
        self._last_ai_sig = sig
        if (self.master_result is not None and
                now - getattr(self, "_last_ai_done", 0.0) < 8.0 and diff < 1.2):
            return
        urgent = bool(self.master_result is not None and diff > 8.0)
        thr = getattr(self, "throttle", None)
        if thr is not None:
            if not thr.ready(now, busy=self.master_busy, enabled=True, urgent=urgent):
                return
            thr.begin(now)
        else:
            if self.master_busy or now - self.master_last < (0.5 if urgent else 0.9):
                return
        self.master_last = now
        self.master_busy = True
        try:
            snap = im.copy()
            snap.thumbnail((640, 640), Image.BILINEAR)
        except Exception:
            snap = im
        override = master_agent.SCENE_UI.get(self.master_scene_var.get(), "auto")
        started = time.monotonic()

        def work():
            res = None
            try:
                res = master_agent.analyze(snap, fast=True, override=override)
                self.master_result = res
                self.master_result_version = getattr(self, "master_result_version", 0) + 1
                self._last_ai_done = time.monotonic()
            except Exception:
                pass
            finally:
                if thr is not None:
                    thr.finish(time.monotonic() - started)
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
                prefix = {"warn": "⚠\u00a0", "tip": "▸\u00a0", "master": "✦\u00a0"}.get(h.get("level"), "▸\u00a0")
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

    def _master_overlay_layer(self, size, res, grid_only=False):
        grid = bool(self.master_grid_var.get()) if hasattr(self, "master_grid_var") else True
        if grid_only:
            cache = getattr(self, "grid_overlay_cache", None)
            key = ("grid", size, grid)
        else:
            cache = getattr(self, "overlay_cache", None)
            ver = getattr(self, "master_result_version", 0)
            key = ("master", size, ver, grid, id(res))
        if cache is None:
            return build_master_overlay_layer(size, res, grid=grid,
                                              grid_only=grid_only, font_fn=cjk_font)
        return cache.get_layer(key, size, lambda s: build_master_overlay_layer(
            s, res, grid=grid, grid_only=grid_only, font_fn=cjk_font))

    def draw_master_overlay(self, im, res, grid_only=False):
        try:
            layer = self._master_overlay_layer(im.size, res, grid_only=grid_only)
            return Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB")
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
        rp = os.path.join(self.outdir, time.strftime("master_report_%Y%m%d_%H%M%S.txt"))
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
            outp = os.path.join(self.outdir, time.strftime("HDR_%Y%m%d_%H%M%S.JPG"))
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
        win.configure(bg="#16191e")
        win.geometry("960x700")
        win.transient(self.root)
        img_path = res.get("graded") or res.get("source")
        img_label = tk.Label(win, bg="#111317")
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

        body = tk.Frame(win, bg="#16191e")
        body.pack(side="top", fill="both", expand=True, padx=8)
        txt = tk.Text(body, bg="#1f2329", fg="#f1f3f5", wrap="word", relief="flat",
                      font=(FONT_FAMILY, 10), padx=8, pady=6)
        sb = tk.Scrollbar(body, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.insert("1.0", res.get("critique", ""))
        txt.configure(state="disabled")

        bar = tk.Frame(win, bg="#16191e")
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
        files = sorted(glob.glob(os.path.join(self.outdir, "IMG_*.JPG")), key=photo_key)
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
                rp = os.path.join(self.outdir, time.strftime("master_report_%Y%m%d_%H%M%S.txt"))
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
        win.configure(bg="#16191e")
        win.geometry("760x640")
        win.transient(self.root)
        txt = tk.Text(win, bg="#1f2329", fg="#e8e8e8", wrap="word", relief="flat",
                      font=(FONT_FAMILY, 10), padx=10, pady=8)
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

