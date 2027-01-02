# -*- coding: utf-8 -*-
"""按场景做克制的大师调色（非破坏性，另存 _master）。"""
import os

import numpy as np
from PIL import Image, ImageFilter

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None

from .utils import _load_pil

# ---------------------------------------------------------------------------
# 大师调色（非破坏性：另存 _master，保留原片）
# ---------------------------------------------------------------------------
GRADE_PROFILES = {
    # wb gains (R,G,B), contrast, shadow_lift, highlight_roll,
    # vibrance, saturation, vignette, warmth, mono, sharpen
    "standard":  dict(gains=(1.0, 1.0, 1.0), contrast=0.10, lift=0.015, roll=0.02,
                      vib=1.06, sat=1.0, vig=0.08, temp=0.0, mono=False, sharp=0.0),
    "portrait":  dict(gains=(1.015, 1.0, 0.99), contrast=0.09, lift=0.02, roll=0.025,
                      vib=1.04, sat=1.0, vig=0.14, temp=0.01, mono=False, sharp=0.0),
    "landscape": dict(gains=(0.99, 1.0, 1.02), contrast=0.20, lift=0.01, roll=0.035,
                      vib=1.22, sat=1.04, vig=0.12, temp=-0.005, mono=False, sharp=0.35),
    "night":     dict(gains=(0.985, 1.0, 1.02), contrast=0.16, lift=0.015, roll=0.03,
                      vib=1.14, sat=1.02, vig=0.18, temp=-0.005, mono=False, sharp=0.15),
    "indoor":    dict(gains=(0.975, 1.0, 1.025), contrast=0.12, lift=0.03, roll=0.03,
                      vib=1.12, sat=1.02, vig=0.12, temp=-0.01, mono=False, sharp=0.15),
    "backlit":   dict(gains=(1.015, 1.0, 0.995), contrast=0.12, lift=0.075, roll=0.055,
                      vib=1.12, sat=1.02, vig=0.10, temp=0.01, mono=False, sharp=0.1),
    "macro":     dict(gains=(1.0, 1.0, 1.0), contrast=0.14, lift=0.015, roll=0.025,
                      vib=1.12, sat=1.06, vig=0.16, temp=0.0, mono=False, sharp=0.45),
    "street":    dict(gains=(1.005, 1.0, 0.995), contrast=0.22, lift=0.01, roll=0.03,
                      vib=1.08, sat=0.96, vig=0.16, temp=0.0, mono=False, sharp=0.25),
    "mono":      dict(gains=(1.0, 1.0, 1.0), contrast=0.26, lift=0.012, roll=0.035,
                      vib=1.0, sat=0.0, vig=0.20, temp=0.0, mono=True, sharp=0.3),
    "none":      None,
}


def grade_image(img, profile="standard", strength=1.0):
    """按场景做克制的电影感/大师调色，返回 PIL RGB（无 cv2 时自动降级）。"""
    prof = GRADE_PROFILES.get(profile)
    if prof is None or strength <= 0:
        return _load_pil(img)
    pil = _load_pil(img)
    H, W = pil.size[1], pil.size[0]
    c = prof["contrast"] * strength
    lift = prof["lift"] * strength
    roll = prof["roll"] * strength
    vig = prof["vig"] * strength
    temp = prof["temp"]
    gains = list(prof["gains"])
    if temp:
        gains = [gains[0] * (1.0 + temp), gains[1], gains[2] * (1.0 - temp)]

    x = np.linspace(0.0, 1.0, 256, dtype=np.float32)

    def _curve_lut(gain):
        v = np.clip(x * float(gain), 0.0, 1.0)
        y = v * (1.0 - c * 0.55) + (v * v * (3.0 - 2.0 * v)) * (c * 0.55)
        y = y + lift * (1.0 - y) ** 2.2 - roll * (y ** 3)
        y = np.clip(y, 0.0, 1.0)
        return (y * 255.0 + 0.5).astype(np.uint8)

    if cv2 is not None:
        rgb = np.asarray(pil, dtype=np.uint8).copy()
        luts = [_curve_lut(g) for g in gains]
        if prof["mono"]:
            for ch in range(3):
                rgb[:, :, ch] = cv2.LUT(rgb[:, :, ch], luts[ch])
            # 黑白通道混合（偏红滤镜效果，肤色与天空更有层次）
            b = cv2.addWeighted(rgb[:, :, 0], 0.36, rgb[:, :, 1], 0.50, 0)
            b = cv2.addWeighted(b, 1.0, rgb[:, :, 2], 0.14, 0)
            rgb = cv2.merge([b, b, b])
        else:
            for ch in range(3):
                rgb[:, :, ch] = cv2.LUT(rgb[:, :, ch], luts[ch])
            # 自然饱和度：低饱和提升多、高饱和保护
            hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
            s = np.linspace(0.0, 1.0, 256, dtype=np.float32)
            vg = 1.0 + (prof["vib"] - 1.0) * strength * (1.0 - s) * 1.6
            sg = 1.0 + (prof["sat"] - 1.0) * strength
            so = np.clip(s * vg * sg, 0.0, 1.0)
            lut_s = (so * 255.0 + 0.5).astype(np.uint8)
            hsv[:, :, 1] = cv2.LUT(hsv[:, :, 1], lut_s)
            rgb = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
        # 暗角
        if vig > 0:
            yy = np.arange(H, dtype=np.float32)
            xx = np.arange(W, dtype=np.float32)
            ny = (yy - (H - 1) / 2.0) / max(1.0, (H - 1) / 2.0)
            nx = (xx - (W - 1) / 2.0) / max(1.0, (W - 1) / 2.0)
            r2 = (nx * nx)[None, :] + (ny * ny)[:, None]
            mask = 1.0 - vig * np.clip(r2 / 2.0, 0.0, 1.0) ** 1.3
            mask_u8 = (np.clip(mask, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
            for ch in range(3):
                rgb[:, :, ch] = cv2.multiply(rgb[:, :, ch], mask_u8, scale=1.0 / 255.0)
        out = Image.fromarray(rgb, "RGB")
    else:
        # 纯 numpy 降级路径
        a = np.asarray(pil, dtype=np.float32) / 255.0
        a = a * np.array(gains, dtype=np.float32)[None, None, :]
        y = a * (1.0 - c * 0.55) + (a * a * (3.0 - 2.0 * a)) * (c * 0.55)
        y = np.clip(y + lift * (1.0 - y) ** 2.2 - roll * (y ** 3), 0.0, 1.0)
        if prof["mono"]:
            L = (0.36 * y[:, :, 0] + 0.50 * y[:, :, 1] + 0.14 * y[:, :, 2])[:, :, None]
            y = np.repeat(L, 3, axis=2)
        else:
            L = (0.299 * y[:, :, 0] + 0.587 * y[:, :, 1] + 0.114 * y[:, :, 2])[:, :, None]
            mx = y.max(axis=2, keepdims=True)
            mn = y.min(axis=2, keepdims=True)
            sat = (mx - mn) / (mx + 1e-4)
            vg = 1.0 + (prof["vib"] - 1.0) * strength * (1.0 - sat) * 1.6
            sg = 1.0 + (prof["sat"] - 1.0) * strength
            y = L + (y - L) * (vg * sg)
        if vig > 0:
            yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
            nx = (xx - (W - 1) / 2.0) / max(1.0, (W - 1) / 2.0)
            ny = (yy - (H - 1) / 2.0) / max(1.0, (H - 1) / 2.0)
            r2 = nx * nx + ny * ny
            y = y * (1.0 - vig * np.clip(r2 / 2.0, 0.0, 1.0) ** 1.3)[:, :, None]
        out = Image.fromarray((np.clip(y, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8), "RGB")
    if prof.get("sharp", 0) > 0 and strength > 0:
        try:
            out = out.filter(ImageFilter.UnsharpMask(
                radius=1.4, percent=int(60 * prof["sharp"] * strength), threshold=3))
        except Exception:
            pass
    return out


def grade_file(src, profile="standard", dst=None, strength=1.0):
    """调色并另存（保留 EXIF）；返回输出路径。"""
    im = Image.open(src)
    im.load()
    exif_bytes = None
    try:
        exif_bytes = im.info.get("exif")
    except Exception:
        pass
    out = grade_image(im, profile, strength)
    if dst is None:
        stem, ext = os.path.splitext(src)
        dst = stem + "_master" + (ext if ext.lower() in (".jpg", ".jpeg") else ".jpg")
    kw = {"quality": 95, "subsampling": 0}
    if exif_bytes:
        kw["exif"] = exif_bytes
    out.save(dst, **kw)
    return dst
