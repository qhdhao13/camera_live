# -*- coding: utf-8 -*-
"""拍摄与任务执行：拍照、延时、定时、B门、包围曝光、视频合成。"""
import glob
import os
import subprocess
import threading
import time
import tkinter as tk
from tkinter import messagebox

from PIL import Image

from .camera import read_camera_info, run_cmd
from .imaging import quality_text
from .options import COUNTS, INTERVALS

class CaptureMixin:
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


