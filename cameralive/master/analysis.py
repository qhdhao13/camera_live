# -*- coding: utf-8 -*-
"""画面分析：曝光、清晰度、色彩、人脸/眼睛、水平线、场景识别、评分与建议。"""
import math
import os
import time

import numpy as np
from PIL import Image

try:
    import cv2
    try:
        cv2.setNumThreads(1)  # 实时分析限单线程，避免多核占用与 CPU 峰值
    except Exception:
        pass
except Exception:  # pragma: no cover
    cv2 = None

from ..paths import MODELS_DIR
from .knowledge import (
    MASTERS, SCENE_LESSON, SCENE_MASTER, SCENES,
)
from .utils import _clamp, _fmt_shutter, _load_pil, _parse_shutter, _resize_rgb

# ---------------------------------------------------------------------------
# 人脸 / 眼睛检测（带缓存，独立于主程序）
# ---------------------------------------------------------------------------
_cascades = None
_eye_cascade = None


def _load_cascades():
    global _cascades, _eye_cascade
    if _cascades is not None:
        return _cascades
    cs = []
    if cv2 is not None:
        for fn in ("haarcascade_frontalface_alt2.xml",
                   "haarcascade_frontalface_default.xml",
                   "lbpcascade_frontalface_improved.xml",
                   "haarcascade_profileface.xml"):
            p = os.path.join(MODELS_DIR, fn)
            if os.path.exists(p):
                try:
                    c = cv2.CascadeClassifier(p)
                    if not c.empty():
                        cs.append((fn, c))
                except Exception:
                    pass
        p = os.path.join(MODELS_DIR, "haarcascade_eye.xml")
        if os.path.exists(p):
            try:
                _eye_cascade = cv2.CascadeClassifier(p)
            except Exception:
                _eye_cascade = None
    _cascades = cs
    return _cascades


def detect_face(rgb_image, maxdim=900):
    """返回最大人脸 (x,y,w,h)（传入图片的像素坐标），失败返回 None。

    用多个级联投票 + 眼睛验证，抑制家具/字画等误检（宁可漏检不要乱报）。
    """
    if cv2 is None:
        return None
    try:
        if isinstance(rgb_image, Image.Image):
            rgb = np.asarray(rgb_image.convert("RGB"))
        else:
            rgb = np.asarray(rgb_image)
        h0, w0 = rgb.shape[:2]
        if h0 < 8 or w0 < 8:
            return None
        sc = min(1.0, maxdim / float(max(w0, h0)))
        if sc < 1.0:
            small = cv2.resize(rgb, (max(1, int(w0 * sc)), max(1, int(h0 * sc))),
                               interpolation=cv2.INTER_AREA)
        else:
            small = rgb
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        gray = cv2.equalizeHist(gray)
        cs = _load_cascades()
        if not cs:
            return None
        minsz = max(24, int(min(gray.shape[:2]) * 0.07))
        frontal = [(n, c) for n, c in cs if not n.startswith("haarcascade_profileface")]
        profile = [(n, c) for n, c in cs if n.startswith("haarcascade_profileface")]

        cands = []  # (x, y, w, h, cascade_name)
        for name, c in frontal:
            try:
                faces = c.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=5,
                                           minSize=(minsz, minsz))
            except Exception:
                faces = []
            for (x, y, w, h) in faces:
                cands.append((int(x), int(y), int(w), int(h), name))

        def iou(a, b):
            ax0, ay0, ax1, ay1 = a[0], a[1], a[0] + a[2], a[1] + a[3]
            bx0, by0, bx1, by1 = b[0], b[1], b[0] + b[2], b[1] + b[3]
            ix = max(0, min(ax1, bx1) - max(ax0, bx0))
            iy = max(0, min(ay1, by1) - max(ay0, by0))
            inter = ix * iy
            if inter <= 0:
                return 0.0
            ua = a[2] * a[3] + b[2] * b[3] - inter
            return inter / float(max(1, ua))

        # 聚类重叠框，统计独立级联票数
        clusters = []
        for cd in cands:
            placed = False
            for cl in clusters:
                if iou(cd, cl["box"]) > 0.3:
                    cl["names"].add(cd[4])
                    if cd[2] * cd[3] > cl["box"][2] * cl["box"][3]:
                        cl["box"] = cd[:4]
                    placed = True
                    break
            if not placed:
                clusters.append({"box": cd[:4], "names": {cd[4]}})
        best = None
        if clusters:
            clusters.sort(key=lambda c: (len(c["names"]), c["box"][2] * c["box"][3]), reverse=True)
            for cl in clusters:
                x, y, w, h = cl["box"]
                if len(cl["names"]) >= 2:
                    best = cl["box"]
                    break
                # 单级联检测：必须检测到眼睛才采信
                eyes = _detect_eyes(small, (x, y, w, h))
                if eyes and len(cl["names"]) >= 1:
                    best = cl["box"]
                    break
        if best is None:
            # 侧脸：要求更高的近邻数
            for name, c in profile:
                try:
                    faces = c.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=8,
                                               minSize=(minsz, minsz))
                except Exception:
                    faces = []
                for (x, y, w, h) in faces:
                    if best is None or w * h > best[2] * best[3]:
                        best = (int(x), int(y), int(w), int(h))
                if best is not None:
                    break
        if best is None:
            return None
        x, y, w, h = best
        return (int(x / sc), int(y / sc), int(w / sc), int(h / sc))
    except Exception:
        return None


def _detect_eyes(rgb, face):
    """在脸部框内检测眼睛，返回原图坐标列表 [(x,y,w,h), ...]。"""
    if cv2 is None or _eye_cascade is None or face is None:
        return []
    try:
        fx, fy, fw, fh = [int(v) for v in face]
        h0, w0 = rgb.shape[:2]
        fx = max(0, fx); fy = max(0, fy)
        fw = min(fw, w0 - fx); fh = min(fh, h0 - fy)
        if fw < 12 or fh < 12:
            return []
        roi = rgb[fy:fy + int(fh * 0.62), fx:fx + fw]
        gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        gray = cv2.equalizeHist(gray)
        eyes = _eye_cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=6,
            minSize=(max(8, int(fw * 0.10)), max(8, int(fh * 0.08))),
            maxSize=(int(fw * 0.45), int(fh * 0.35)))
        out = []
        for (x, y, w, h) in eyes:
            out.append((fx + int(x), fy + int(y), int(w), int(h)))
        return out[:3]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# 分析核心
# ---------------------------------------------------------------------------
_saliency = None


def _get_saliency():
    global _saliency
    if _saliency is None and cv2 is not None:
        try:
            _saliency = cv2.saliency.StaticSaliencySpectralResidual_create()
        except Exception:
            _saliency = False
    return _saliency or None


def _lap_var(gray):
    if gray is None or gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0
    return float(np.var(4 * gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1]
                        - gray[1:-1, :-2] - gray[1:-1, 2:]))


def _saliency_subject(rgb):
    """返回 (cx, cy, bbox(x0,y0,x1,y1))，归一化坐标；失败返回 None。"""
    if cv2 is None:
        return None
    try:
        h, w = rgb.shape[:2]
        sw = 200
        sh = max(16, int(h * sw / max(1, w)))
        small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
        sm = _get_saliency()
        if sm is not None:
            ok, m = sm.computeSaliency(small)
            if not ok or m is None:
                return None
            m = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 2.0)
        else:
            g = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32)
            gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
            m = cv2.GaussianBlur(np.hypot(gx, gy), (0, 0), 3.0)
        m = m - m.min()
        if float(m.max()) <= 1e-6:
            return None
        m = m / float(m.max())
        thr = max(0.45, float(np.percentile(m, 88)))
        mask = m >= thr
        if not mask.any():
            return None
        ys, xs = np.nonzero(mask)
        wts = m[ys, xs]
        cx = float((xs * wts).sum() / max(1e-6, wts.sum())) / sw
        cy = float((ys * wts).sum() / max(1e-6, wts.sum())) / sh
        x0 = float(xs.min()) / sw; x1 = float(xs.max() + 1) / sw
        y0 = float(ys.min()) / sh; y1 = float(ys.max() + 1) / sh
        return cx, cy, (x0, y0, x1, y1)
    except Exception:
        return None


def _detect_horizon(gray_u8):
    """返回 (tilt_deg, horizon_y_norm, found)。tilt: 画面向右下倾斜为正。"""
    if cv2 is None:
        return 0.0, None, False
    try:
        h, w = gray_u8.shape[:2]
        tw = 480
        th = max(16, int(h * tw / max(1, w)))
        small = cv2.resize(gray_u8, (tw, th), interpolation=cv2.INTER_AREA)
        edges = cv2.Canny(small, 40, 120)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=45,
                                minLineLength=max(30, int(tw * 0.22)),
                                maxLineGap=18)
        if lines is None:
            return 0.0, None, False
        cand = []
        for ln in lines[:, 0, :]:
            x1, y1, x2, y2 = [float(v) for v in ln]
            dx = x2 - x1
            if abs(dx) < 1e-3:
                continue
            ang = math.degrees(math.atan2(y2 - y1, dx))
            if ang > 90:
                ang -= 180
            if ang < -90:
                ang += 180
            if abs(ang) <= 12:  # 近水平线
                length = math.hypot(dx, y2 - y1)
                cand.append((ang, (y1 + y2) / 2.0 / th, length))
        if not cand:
            return 0.0, None, False
        tot = sum(c[2] for c in cand)
        if tot <= 0:
            return 0.0, None, False
        tilt = sum(c[0] * c[2] for c in cand) / tot
        hy = sum(c[1] * c[2] for c in cand) / tot
        # 太靠近上下边缘的线条不算地平线
        if hy < 0.03 or hy > 0.97:
            return 0.0, None, False
        return float(tilt), float(hy), True
    except Exception:
        return 0.0, None, False


def analyze(img, fast=False, face=None, exif=None, override=None):
    """分析一帧/一张照片，返回结构化结果（永不死机）。"""
    t0 = time.time()
    result = {
        "scene": "general",
        "scene_name": SCENES["general"],
        "metrics": {},
        "scores": {},
        "total": 0.0,
        "grade": "—",
        "hints": [],
        "highlights": [],
        "master": MASTERS["bresson"],
        "lesson": SCENE_LESSON["general"],
        "elapsed": 0.0,
    }
    try:
        pil = _load_pil(img)
        if exif is None:
            exif = {}
        target_w = 640 if fast else 1000
        work = _resize_rgb(pil, target_w)
        rgb = np.asarray(work, dtype=np.uint8)
        H, W = rgb.shape[:2]
        scale = W / float(pil.size[0]) if pil.size[0] else 1.0

        # ---- 亮度 / 曝光 ----
        gray_f = (0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]).astype(np.float32)
        gray_u8 = np.clip(gray_f, 0, 255).astype(np.uint8)
        pct = [float(x) for x in np.percentile(gray_f, [0.5, 1, 5, 10, 50, 90, 95, 99, 99.5])]
        p0, p1, p5, p10, p50, p90, p95, p99, p995 = pct
        mean = float(gray_f.mean())
        hi_mask = gray_f >= p90
        hi_mean = float(gray_f[hi_mask].mean()) if hi_mask.any() else mean
        clip_hi = float((gray_f > 250).mean() * 100.0)
        clip_lo = float((gray_f < 6).mean() * 100.0)
        contrast = p95 - p5
        # 高光溢出：接近纯白的大块区域
        if cv2 is not None:
            clip_mask = (gray_u8 >= 248).astype(np.uint8)
            nlab, labels, stats, _ = cv2.connectedComponentsWithStats(clip_mask, 8)
            big_clip = 0
            if nlab > 1:
                big_clip = int((stats[1:, cv2.CC_STAT_AREA] > 120).sum())
        else:
            big_clip = 0

        # ---- 清晰度 / 噪声（统一在 640 宽尺度上度量，实时与成片可比） ----
        if W == 640:
            g640 = gray_u8
        elif cv2 is not None:
            g640 = cv2.resize(gray_u8, (640, max(8, int(H * 640.0 / W))),
                              interpolation=cv2.INTER_AREA)
        else:
            g640 = np.asarray(Image.fromarray(gray_u8).resize(
                (640, max(8, int(H * 640.0 / W))), Image.BILINEAR))
        g640f = g640.astype(np.float32)
        H640, W640 = g640f.shape[:2]
        sx640 = W640 / float(W)
        sy640 = H640 / float(H)
        sharp_full = _lap_var(g640f)
        ch0 = int(H640 * 0.25); ch1 = int(H640 * 0.75)
        cw0 = int(W640 * 0.25); cw1 = int(W640 * 0.75)
        sharp_center = _lap_var(g640f[ch0:ch1, cw0:cw1])
        noise = 0.0
        try:
            med = cv2.medianBlur(g640, 3).astype(np.float32) if cv2 is not None else g640.astype(np.float32)
            resid = g640f - med
            flat = np.abs(resid) < 12
            if flat.any():
                noise = float(np.median(np.abs(resid[flat])) * 1.4826)
        except Exception:
            pass

        # ---- 色彩 ----
        R = rgb[:, :, 0].astype(np.float32)
        G = rgb[:, :, 1].astype(np.float32)
        B = rgb[:, :, 2].astype(np.float32)
        rmean, gmean, bmean = float(R.mean()), float(G.mean()), float(B.mean())
        warm = (rmean - bmean) / (rmean + bmean + 1.0)
        gray_safe = gray_f + 1e-3
        sat = (np.maximum(np.maximum(R, G), B) - np.minimum(np.minimum(R, G), B)) / (np.maximum(np.maximum(R, G), B) + 1.0)
        sat_mean = float(sat.mean())
        green_frac = float(((G > R + 8) & (G > B + 4)).mean())
        blue_frac = float(((B > R + 14) & (B > G + 4)).mean())
        warm_frac = float((R > B + 22).mean())
        if cv2 is not None:
            hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
            hmean = hsv
            edges = cv2.Canny(gray_u8, 60, 150)
            edge_density = float((edges > 0).mean())
        else:
            edge_density = 0.0

        # ---- 人脸 / 眼睛 ----
        fbox = face
        if fbox is None and cv2 is not None:
            fbox = detect_face(work, maxdim=640 if fast else 900)
            if fbox is not None and scale != 1.0:
                # 保持 work 坐标（后续统一换算到 work 尺寸）
                pass
        face_area = 0.0
        face_center = None
        face_sharp = sharp_full
        eye_sharp = None
        face_left_ratio = 1.0
        face_mean = None
        bg_mean = None
        backlight_ratio = 0.0
        eyes = []
        if fbox is not None:
            fx, fy, fw, fh = [int(v) for v in fbox]
            fx = max(0, fx); fy = max(0, fy)
            fw = min(fw, W - fx); fh = min(fh, H - fy)
            if fw > 8 and fh > 8:
                face_area = (fw * fh) / float(W * H)
                face_center = ((fx + fw / 2.0) / W, (fy + fh / 2.0) / H)
                fgray = gray_f[fy:fy + fh, fx:fx + fw]
                face_mean = float(fgray.mean())
                gx0 = int(fx * sx640); gy0 = int(fy * sy640)
                gx1 = max(gx0 + 2, int((fx + fw) * sx640))
                gy1 = max(gy0 + 2, int((fy + fh) * sy640))
                face_sharp = _lap_var(g640f[gy0:gy1, gx0:gx1])
                lw = max(1, fw // 2)
                lm = float(fgray[:, :lw].mean())
                rm = float(fgray[:, lw:].mean())
                if min(lm, rm) > 1:
                    face_left_ratio = max(lm, rm) / max(1.0, min(lm, rm))
                mask = np.ones((H, W), dtype=bool)
                ex = int(fw * 0.30); ey = int(fh * 0.30)
                x0 = max(0, fx - ex); x1 = min(W, fx + fw + ex)
                y0 = max(0, fy - ey); y1 = min(H, fy + fh + ey)
                mask[y0:y1, x0:x1] = False
                if mask.any():
                    bg_mean = float(gray_f[mask].mean())
                    backlight_ratio = bg_mean - face_mean
                eyes = _detect_eyes(rgb, (fx, fy, fw, fh))
                if eyes:
                    vals = []
                    for (ex0, ey0, ew, eh) in eyes:
                        a0 = int(ex0 * sx640); b0 = int(ey0 * sy640)
                        a1 = max(a0 + 2, int((ex0 + ew) * sx640))
                        b1 = max(b0 + 2, int((ey0 + eh) * sy640))
                        vals.append(_lap_var(g640f[b0:b1, a0:a1]))
                    eye_sharp = max(vals)
                    if eye_sharp is not None:
                        face_sharp = max(face_sharp, eye_sharp * 0.8)
        face_norm = None
        if face_center is not None and fw > 8:
            face_norm = (fx / W, fy / H, fw / W, fh / H)

        # ---- 主体显著性 ----
        sal = _saliency_subject(rgb)
        if face_center is not None:
            subj = face_center
            subj_bbox = face_norm
        elif sal is not None:
            subj = (sal[0], sal[1])
            subj_bbox = sal[2]
        else:
            subj = (0.5, 0.5)
            subj_bbox = None

        # ---- 水平线 / 倾斜 ----
        tilt, horizon_y, horizon_found = _detect_horizon(g640)

        # ---- 构图 ----
        thirds_pts = [(1 / 3.0, 1 / 3.0), (2 / 3.0, 1 / 3.0),
                      (1 / 3.0, 2 / 3.0), (2 / 3.0, 2 / 3.0)]
        thirds_dist = min(math.hypot(subj[0] - tx, subj[1] - ty) for tx, ty in thirds_pts)
        center_dist = math.hypot(subj[0] - 0.5, subj[1] - 0.5)
        thirds_ok = thirds_dist <= 0.14
        headroom = None
        face_scale = None
        if face_norm is not None:
            headroom = face_norm[1]
            face_scale = face_norm[3]
        subj_size = None
        if subj_bbox is not None:
            subj_size = max(subj_bbox[2] - subj_bbox[0], subj_bbox[3] - subj_bbox[1])

        metrics = {
            "mean": round(mean, 1), "median": round(p50, 1),
            "p1": round(p1, 1), "p5": round(p5, 1), "p90": round(p90, 1),
            "p95": round(p95, 1), "p99": round(p99, 1),
            "hi_mean": round(hi_mean, 1), "clip_hi": round(clip_hi, 2),
            "clip_lo": round(clip_lo, 2), "big_clip": big_clip,
            "contrast": round(contrast, 1),
            "sharp": round(sharp_full, 1), "sharp_center": round(sharp_center, 1),
            "face_sharp": round(face_sharp, 1),
            "eye_sharp": None if eye_sharp is None else round(eye_sharp, 1),
            "noise": round(noise, 2), "sat": round(sat_mean, 3),
            "warm": round(warm, 3), "warm_frac": round(warm_frac, 3),
            "green_frac": round(green_frac, 3), "blue_frac": round(blue_frac, 3),
            "edge_density": round(edge_density, 3),
            "tilt": round(tilt, 2), "horizon_y": None if horizon_y is None else round(horizon_y, 3),
            "horizon_found": bool(horizon_found),
            "subject": [round(subj[0], 3), round(subj[1], 3)],
            "thirds_dist": round(thirds_dist, 3), "thirds_ok": bool(thirds_ok),
            "center_dist": round(center_dist, 3),
            "face_area": round(face_area, 4),
            "face_center": None if face_center is None else [round(face_center[0], 3), round(face_center[1], 3)],
            "face_box": None if face_norm is None else [round(v, 4) for v in face_norm],
            "headroom": None if headroom is None else round(headroom, 3),
            "face_scale": None if face_scale is None else round(face_scale, 3),
            "face_mean": None if face_mean is None else round(face_mean, 1),
            "bg_mean": None if bg_mean is None else round(bg_mean, 1),
            "backlight_ratio": round(backlight_ratio, 1),
            "face_lr_ratio": round(face_left_ratio, 2),
            "subj_size": None if subj_size is None else round(subj_size, 3),
            "face_found": bool(face_center is not None),
            "eyes": [[int(v) for v in e] for e in eyes],
        }

        # ---- 场景识别 ----
        scene = classify_scene(metrics, override=override)
        result["scene"] = scene
        result["scene_name"] = SCENES.get(scene, scene)
        result["metrics"] = metrics

        # ---- 评分 / 建议 ----
        scores = score_metrics(metrics, scene, exif)
        hints, highlights = build_hints(metrics, scene, exif)
        total = sum(scores.values())
        result["scores"] = {k: round(v, 1) for k, v in scores.items()}
        result["total"] = round(float(total), 1)
        result["grade"] = grade_of(total)
        result["hints"] = hints
        result["highlights"] = highlights
        mk = SCENE_MASTER.get(scene, "bresson")
        result["master_key"] = mk
        result["master"] = MASTERS[mk]
        result["lesson"] = SCENE_LESSON.get(scene, SCENE_LESSON["general"])
        result["elapsed"] = round(time.time() - t0, 3)
    except Exception as e:
        result["error"] = str(e)
        result["elapsed"] = round(time.time() - t0, 3)
    return result


def classify_scene(m, override=None):
    if override and override != "auto":
        return override if override in SCENES else "general"
    face = m.get("face_found")
    mean = m.get("mean", 100)
    p95 = m.get("p95", 180)
    hi_mean = m.get("hi_mean", 160)
    clip = m.get("clip_hi", 0.0)
    back = m.get("backlight_ratio", 0.0)
    fm = m.get("face_mean")
    face_area = m.get("face_area", 0.0)
    green = m.get("green_frac", 0.0)
    blue = m.get("blue_frac", 0.0)
    warm_frac = m.get("warm_frac", 0.0)
    contrast = m.get("contrast", 100)
    horizon = m.get("horizon_found", False)
    edge = m.get("edge_density", 0.0)

    if face and face_area >= 0.006:
        if back > 26 and (fm is not None and fm < 135) and p95 > 140:
            return "backlit"
        return "portrait"
    if mean < 45 or (p95 < 100 and mean < 70):
        return "night"
    if green > 0.12 or (blue > 0.12 and horizon and green > 0.04):
        return "landscape"
    if mean < 92:
        if hi_mean > 190 and clip > 1.0:
            return "night"
        return "indoor"
    if clip > 2.5 and mean < 125 and contrast > 150:
        return "backlit"
    if horizon and (contrast > 65) and (warm_frac > 0.28 or blue > 0.03 or green > 0.03):
        return "landscape"
    if horizon and contrast > 95 and edge < 0.14:
        return "landscape"
    if edge > 0.16:
        return "street"
    return "general"


def grade_of(total):
    if total >= 88:
        return "S"
    if total >= 78:
        return "A"
    if total >= 65:
        return "B"
    if total >= 50:
        return "C"
    return "D"


def score_metrics(m, scene, exif=None):
    exif = exif or {}
    # ---- 曝光 30 ----
    exp = 30.0
    clip = m.get("clip_hi", 0.0)
    hi = m.get("hi_mean", 160)
    mean = m.get("mean", 110)
    contrast = m.get("contrast", 100)
    lowkey = scene in ("night",)
    if clip > 5:
        exp -= 20
    elif clip > 2:
        exp -= 12
    elif clip > 0.8:
        exp -= 5
    if m.get("big_clip", 0) >= 2:
        exp -= 4
    if hi > 210 and not lowkey:
        exp -= 8
    elif hi > 198 and not lowkey:
        exp -= 3
    if hi < 100:
        exp -= (100 - hi) * (0.15 if lowkey else 0.40)
    elif hi < 125 and not lowkey:
        exp -= (125 - hi) * 0.25
    if mean < 50:
        exp -= (50 - mean) * (0.25 if lowkey else 0.55)
    elif mean < 72 and not lowkey:
        exp -= (72 - mean) * 0.25
    if contrast < 55 and scene not in ("night",):
        exp -= 4
    exp = _clamp(exp, 0, 30)

    # ---- 对焦 25 ----
    sharp = m.get("sharp", 0.0)
    if m.get("face_found"):
        sharp = max(m.get("face_sharp", 0.0) * 0.9, sharp * 0.5)
    if sharp >= 95:
        foc = 25.0
    elif sharp >= 60:
        foc = 23.0
    elif sharp >= 38:
        foc = 20.0
    elif sharp >= 25:
        foc = 16.0
    elif sharp >= 14:
        foc = 10.0
    elif sharp >= 7:
        foc = 6.0
    else:
        foc = 2.5
    sh = _parse_shutter(exif.get("ExposureTime")) if exif else None
    if sh is not None:
        # 手持安全快门粗略判定
        if sh > 1 / 30.0 and scene not in ("night", "landscape"):
            foc *= 0.82
        elif sh > 1 / 15.0 and scene not in ("night", "landscape"):
            foc *= 0.7
    foc = _clamp(foc, 0, 25)

    # ---- 构图 20 ----
    comp = 8.0
    if m.get("thirds_ok"):
        comp += 5
    elif m.get("center_dist", 1.0) < 0.12:
        comp += 2.5  # 中心对称也可成立
    tilt = abs(m.get("tilt", 0.0))
    if m.get("horizon_found"):
        comp += 3.0 if tilt < 1.0 else (1.5 if tilt < 2.5 else 0.0)
    else:
        comp += 1.5
    if m.get("face_found"):
        hr = m.get("headroom")
        fs = m.get("face_scale")
        if hr is not None:
            if 0.06 <= hr <= 0.24:
                comp += 3.0
            elif 0.03 <= hr <= 0.34:
                comp += 1.5
            else:
                comp -= 2.0
        if fs is not None:
            if 0.22 <= fs <= 0.62:
                comp += 2.0
            elif 0.10 <= fs <= 0.75:
                comp += 1.0
            else:
                comp -= 1.5
        if m.get("face_lr_ratio", 1.0) <= 1.8:
            comp += 1.0
    else:
        sz = m.get("subj_size")
        if sz is not None and 0.18 <= sz <= 0.7:
            comp += 2.5
        if m.get("edge_density", 0.0) < 0.10:
            comp += 1.5
    hy = m.get("horizon_y")
    if scene == "landscape" and hy is not None:
        if 0.28 <= hy <= 0.40 or 0.60 <= hy <= 0.72:
            comp += 2.0
        elif 0.42 <= hy <= 0.58:
            comp -= 1.0
    if m.get("backlight_ratio", 0.0) > 60 and scene != "backlit":
        comp -= 1.5
    comp = _clamp(comp, 0, 20)

    # ---- 色彩/光线质感 15 ----
    col = 10.0
    warm = m.get("warm", 0.0)
    sat = m.get("sat", 0.2)
    noise = m.get("noise", 0.0)
    if abs(warm) < 0.10:
        col += 1.5
    elif abs(warm) < 0.22:
        col += 0.5
    else:
        col -= 2.0
    if 0.14 <= sat <= 0.45:
        col += 2.0
    elif sat < 0.08:
        col -= 2.0
    elif sat > 0.6:
        col -= 1.5
    if contrast >= 80:
        col += 1.0
    if noise > 6:
        col -= 2.0
    elif noise > 3:
        col -= 1.0
    iso = exif.get("ISO") if exif else None
    try:
        if iso and float(iso) >= 6400:
            col -= 2.0
        elif iso and float(iso) >= 3200:
            col -= 0.8
    except Exception:
        pass
    if scene == "night" and m.get("clip_hi", 0) > 1.5:
        col -= 1.5
    col = _clamp(col, 0, 15)

    # ---- 表现力/故事感 10 ----
    imp = 4.0
    if m.get("thirds_ok"):
        imp += 2.0
    if m.get("face_found"):
        if m.get("eye_sharp") and m.get("face_sharp", 0) >= 25:
            imp += 1.5
        if m.get("backlight_ratio", 0) > 25:
            imp += 1.0
        if m.get("face_area", 0) >= 0.04:
            imp += 1.0
    else:
        if m.get("subj_size") and 0.2 <= m["subj_size"] <= 0.6:
            imp += 1.5
        if m.get("horizon_found") and abs(m.get("tilt", 0)) < 1.5:
            imp += 1.0
    if 85 <= contrast <= 185:
        imp += 1.5
    if scene in ("street", "backlit", "night"):
        imp += 0.5
    imp = _clamp(imp, 0, 10)

    return {"exposure": exp, "focus": foc, "composition": comp,
            "color": col, "impact": imp}


def build_hints(m, scene, exif=None):
    """返回 (hints, highlights)。hints 按重要度排序，每条 {level,text}。"""
    exif = exif or {}
    hints = []
    lights = []

    clip = m.get("clip_hi", 0.0)
    hi = m.get("hi_mean", 160)
    mean = m.get("mean", 110)
    sharp = m.get("sharp", 0.0)
    lowkey = scene in ("night",)

    # ---------- 曝光 ----------
    if m.get("big_clip", 0) >= 2 or clip > 5:
        hints.append({"level": "warn",
                      "text": f"高光过曝 {clip:.1f}%：曝光补偿 -0.7EV 保护高光（亚当斯：亮部一旦溢出就再也救不回）"})
    elif clip > 1.2 or (hi > 205 and not lowkey):
        hints.append({"level": "warn",
                      "text": f"高光偏亮（亮部均值 {hi:.0f}）：减 0.3～0.7EV，或对高光点测光"})
    elif lowkey and clip > 0.8:
        hints.append({"level": "warn", "text": f"夜景灯光溢出 {clip:.1f}%：减 0.3～0.7EV 保住灯芯细节"})
    if hi < 100 and not lowkey:
        hints.append({"level": "warn",
                      "text": f"整体偏暗（亮部均值 {hi:.0f}）：加 +0.3～+0.7EV 或提高 ISO（宁可暗部略欠，也不要高光溢出）"})
    elif hi < 120 and not lowkey:
        hints.append({"level": "tip", "text": "画面略暗：可 +0.3EV，或等主体更靠近光源"})
    if m.get("clip_lo", 0) > 2.5 and scene not in ("night",):
        hints.append({"level": "tip", "text": f"暗部死黑 {m['clip_lo']:.1f}%：略提曝光或对暗部补一点光"})
    if m.get("contrast", 0) > 175 and scene in ("landscape", "backlit", "street"):
        hints.append({"level": "tip", "text": "光比很大：用 -1/0/+1EV 包围曝光后合成 HDR，可兼顾天空与暗部"})
    if m.get("backlight_ratio", 0) > 28:
        hints.append({"level": "warn",
                      "text": f"逆光：背景比脸部亮 {m['backlight_ratio']:.0f}：改点测光对脸部并 +0.7EV，或用反光板/闪光灯补光"})

    # ---------- 对焦 / 稳定 ----------
    fsharp = m.get("face_sharp", sharp) if m.get("face_found") else sharp
    if fsharp < 12 and sharp < 22:
        hints.append({"level": "warn",
                      "text": "画面偏软/可能抖动：快门提到 1/125 以上（提高 ISO）并稳持机身，或使用三脚架"})
    elif fsharp < 25:
        if m.get("face_found"):
            hints.append({"level": "warn", "text": "脸部不够清晰：对焦到眼睛，半按/点按对焦后屏息按下快门（卡什：对焦永远在眼睛）"})
        else:
            hints.append({"level": "tip", "text": "细节略软：缩小一档光圈或提高快门速度，避免失焦与微震"})
    sh = _parse_shutter(exif.get("ExposureTime"))
    if sh is not None:
        try:
            if sh > 1 / 40.0 and scene not in ("night", "landscape"):
                hints.append({"level": "warn", "text": f"快门 {_fmt_shutter(sh)} 偏慢：手持建议 ≥1/125，适当提高 ISO"})
        except Exception:
            pass
    if exif.get("ISO"):
        try:
            iso = float(exif["ISO"])
            if iso >= 6400:
                hints.append({"level": "warn", "text": f"ISO {int(iso)} 噪点风险高：光线允许时降到 3200 以下，或压低快门/开大光圈"})
            elif iso >= 3200 and scene == "portrait":
                hints.append({"level": "tip", "text": f"ISO {int(iso)} 偏高：人像可找窗光/补光，降到 1600 以下皮肤更细腻"})
        except Exception:
            pass

    # ---------- 构图 ----------
    tilt = abs(m.get("tilt", 0.0))
    if m.get("horizon_found") and tilt >= 1.2:
        hints.append({"level": "warn",
                      "text": f"水平线倾斜 {tilt:.1f}°：微调相机保持水平（风光/建筑尤其重要）"})
    if m.get("face_found"):
        fs = m.get("face_scale")
        hr = m.get("headroom")
        if fs is not None and fs < 0.14:
            hints.append({"level": "tip", "text": f"人物偏小（占高 {fs*100:.0f}%）：靠近或变焦，让人物占画面 1/4～1/2 更有力量"})
        elif fs is not None and fs > 0.68:
            hints.append({"level": "tip", "text": "人物太满：后退半步或缩短焦距，留出肩部与呼吸空间"})
        if hr is not None and hr < 0.03:
            hints.append({"level": "tip", "text": "头顶太贴边：上方留一点空间，画面更从容"})
        elif hr is not None and hr > 0.34:
            hints.append({"level": "tip", "text": "头顶留白过多：稍微下压取景或靠近"})
        if not m.get("thirds_ok") and m.get("center_dist", 1.0) >= 0.12:
            sx, sy = m.get("subject", [0.5, 0.5])
            hint_x = "右侧" if sx < 0.5 else "左侧"
            hint_y = "上方" if sy < 0.5 else "下方"
            hints.append({"level": "tip",
                          "text": f"主体偏画面{hint_x}{hint_y}：把眼睛/主体移到三分线交叉点（三分法）更有张力"})
        if m.get("face_lr_ratio", 1.0) > 1.7:
            hints.append({"level": "tip",
                          "text": f"面部左右光比 {m['face_lr_ratio']:.1f}:1：暗侧用反光板/白墙/手机补一点光，光影更柔和"})
        if m.get("backlight_ratio", 0) > 20 and scene != "backlit":
            hints.append({"level": "tip", "text": "人物背光：让主体面向光源或侧对窗光，眼神光会立刻亮起来"})
    else:
        if not m.get("thirds_ok"):
            sx, sy = m.get("subject", [0.5, 0.5])
            hint_x = "左" if sx < 0.42 else ("右" if sx > 0.58 else "")
            hint_y = "上" if sy < 0.42 else ("下" if sy > 0.58 else "")
            if hint_x or hint_y:
                hints.append({"level": "tip",
                              "text": f"视觉重心偏{hint_y}{hint_x}：把主体放到三分线交叉点或黄金分割点，构图更有章法"})
        hy = m.get("horizon_y")
        if scene == "landscape" and hy is not None and 0.42 <= hy <= 0.58:
            which = "上三分线（多留地面）" if m.get("green_frac", 0) > 0.08 else "下三分线（多留天空）"
            hints.append({"level": "tip", "text": f"地平线居中显呆板：放到{which}，画面立刻有主次"})
        if m.get("edge_density", 0) > 0.17:
            hints.append({"level": "tip", "text": "画面元素偏多：寻找一个明确主体，用前景或留白做减法（布列松：简洁才有力量）"})

    # ---------- 色彩 ----------
    warm = m.get("warm", 0.0)
    if scene in ("indoor", "night") and warm > 0.16:
        hints.append({"level": "tip", "text": "画面偏暖黄：白平衡可试 Tungsten（钨丝灯）或 3200K，白墙与肤色更干净"})
    elif warm > 0.25 and scene in ("portrait", "street"):
        hints.append({"level": "tip", "text": "整体偏黄：白平衡改日光/自动，或后期降一点黄"})
    elif warm < -0.13:
        hints.append({"level": "tip", "text": "画面偏冷蓝：白平衡可改 Cloudy/日光，或后期加暖"})
    if m.get("sat", 0.2) < 0.10 and scene not in ("night",):
        hints.append({"level": "tip", "text": "色彩偏淡：可等黄金时刻的光，或后期提高自然饱和度"})

    # ---------- 场景专属大师建议 ----------
    if scene == "portrait":
        hints.append({"level": "master", "text": "人像心法：先让背景干净、光落在脸上，再把眼睛放到上三分线；表情永远比参数重要。"})
    elif scene == "landscape":
        hints.append({"level": "master", "text": "风光心法：前景引导→中景主体→远景层次；f/8～f/11、ISO 100、低机位，日出日落前后二十分钟最佳。"})
    elif scene == "night":
        hints.append({"level": "master", "text": "夜景心法：三脚架 + ISO 100～400 + 2～8 秒长曝光；蓝调时刻（日落后 20 分钟）天空最美。"})
    elif scene == "indoor":
        hints.append({"level": "master", "text": "室内心法：靠窗、关顶灯、找侧光；稳持相机并让快门 ≥1/60，必要时提高 ISO 比拍糊更值得。"})
    elif scene == "backlit":
        hints.append({"level": "master", "text": "逆光心法：对脸测光并 +0.7EV，或拍 -1/0/+1EV 包围；剪影与轮廓光也是高级表达。"})
    elif scene == "action":
        hints.append({"level": "master", "text": "运动心法：快门 ≥1/500、AI Servo 连续追焦、连拍；预判动作高潮前一瞬按下快门。"})
    elif scene == "macro":
        hints.append({"level": "master", "text": "微距心法：f/8～f/11 保景深，精确对焦最关键的细节；背景越干净主体越突出。"})
    elif scene == "street":
        hints.append({"level": "master", "text": "街拍心法：先构好背景等主体走入画面（决定性瞬间）；给运动方向留出前方空间。"})
    else:
        hints.append({"level": "master", "text": SCENE_LESSON.get(scene, SCENE_LESSON["general"])})

    # ---------- 亮点 ----------
    if clip <= 0.8 and 120 <= hi <= 200:
        lights.append("曝光控制到位，高光细节保留良好")
    if m.get("face_found") and m.get("face_sharp", 0) >= 25:
        lights.append("面部清晰，对焦落在主体上")
    elif not m.get("face_found") and sharp >= 38:
        lights.append("画面锐利，细节扎实")
    if m.get("thirds_ok"):
        lights.append("主体位于三分线附近，构图有章法")
    if m.get("horizon_found") and abs(m.get("tilt", 0)) < 1.0:
        lights.append("水平线端正")
    if 0.14 <= m.get("sat", 0) <= 0.45 and abs(warm) <= 0.12:
        lights.append("色彩与白平衡自然")
    if not lights:
        lights.append("已完成基础曝光与对焦记录，下一步按建议优化即可")

    # 排序：warn > tip > master
    order = {"warn": 0, "tip": 1, "master": 2}
    hints.sort(key=lambda h: order.get(h.get("level", "tip"), 3))
    return hints[:8], lights

