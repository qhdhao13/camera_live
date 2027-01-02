# -*- coding: utf-8 -*-
"""照片回看、删除、相机卡同步与文件夹管理。"""
import glob
import os
import subprocess
import threading
import time
import tkinter as tk
from tkinter import messagebox

from PIL import Image, ImageTk

from .camera import parse_card_files, photo_key, run_cmd
from .theme import FONT_FAMILY

class GalleryMixin:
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


