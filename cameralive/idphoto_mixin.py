# -*- coding: utf-8 -*-
"""证件照与辅助叠加：参考框、人脸裁剪、换底与排版。"""
import os
import threading
import time

import numpy as np
from PIL import Image

try:
    import cv2
except Exception:
    cv2 = None

from .imaging import (
    detect_face, id_crop_box, load_face_cascades, make_print_sheet,
    quality_text, replace_background,
)
from .options import H, ID_BG, ID_SPECS, W
from .overlays import draw_face_box, draw_guide, draw_histogram

class IdPhotoMixin:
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


