# -*- coding: utf-8 -*-
"""图像处理：质检、人脸检测、证件照裁剪/换底/排版。"""
import os
import threading

import numpy as np
from PIL import Image

try:
    import cv2
except Exception:
    cv2 = None

from .paths import MODELS_DIR, default_outdir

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


def make_print_sheet(id_img, spec, ts, outdir=None):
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
    path = os.path.join(outdir or default_outdir(), f"idphoto_print6_{tw}x{th}_{ts}.jpg")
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




def frame_signature(im, size=(32, 24)):
    """生成轻量灰度缩略签名，用于判断实时画面是否发生明显变化。"""
    try:
        return im.convert("L").resize(size, Image.BILINEAR).tobytes()
    except Exception:
        return None


def signature_diff(a, b):
    """两个画面签名的平均绝对差（0–255），用于场景变化检测。"""
    if not a or not b or len(a) != len(b):
        return 255.0
    return sum(abs(x - y) for x, y in zip(a, b)) / float(len(a))
