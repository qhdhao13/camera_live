# -*- coding: utf-8 -*-
"""图像/曝光/相机参数的小工具。"""
import os
import re

import numpy as np
from PIL import Image

from .knowledge import EC_STEPS, ISO_STEPS, SETTING_ORDER

# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _load_pil(img):
    if isinstance(img, (str, os.PathLike)):
        im = Image.open(img)
        im.load()
        return im.convert("RGB")
    if isinstance(img, np.ndarray):
        a = img
        if a.ndim == 2:
            a = np.stack([a, a, a], axis=-1)
        elif a.shape[2] == 4:
            a = a[:, :, :3]
        if a.shape[2] == 3 and str(a.dtype) == "uint8":
            # assume RGB (viewer uses PIL RGB); cv2 BGR callers should convert
            return Image.fromarray(a)
    if hasattr(img, "convert"):
        return img.convert("RGB")
    raise TypeError("unsupported image: %r" % type(img))


def _resize_rgb(pil, max_w):
    w, h = pil.size
    if max(w, h) <= max_w:
        return pil
    sc = max_w / float(max(w, h))
    return pil.resize((max(8, int(w * sc)), max(8, int(h * sc))), Image.LANCZOS)


def _parse_shutter(s):
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip()
    try:
        if "/" in s:
            a, b = s.split("/")
            return float(a) / float(b)
        return float(s)
    except Exception:
        return None


def _fmt_shutter(sh):
    if sh is None:
        return "?"
    if sh >= 1:
        return f"{sh:.1f}s"
    return f"1/{int(round(1.0 / sh))}"


def fmt_settings(settings):
    names = {
        "/main/capturesettings/autoexposuremode": "模式",
        "/main/capturesettings/aperture": "光圈",
        "/main/imgsettings/iso": "ISO",
        "/main/capturesettings/shutterspeed": "快门",
        "/main/capturesettings/exposurecompensation": "曝光补偿",
        "/main/capturesettings/meteringmode": "测光",
        "/main/imgsettings/whitebalance": "白平衡",
        "/main/capturesettings/picturestyle": "照片风格",
        "/main/capturesettings/focusmode": "对焦模式",
        "/main/capturesettings/drivemode": "驱动模式",
    }
    out = []
    for k in SETTING_ORDER:
        if k in settings:
            label = names.get(k, k.split("/")[-1])
            v = settings[k]
            if k.endswith("/aperture"):
                v = "f/" + str(v)
            if k.endswith("/exposurecompensation"):
                try:
                    v = f"{float(v):+.1f} EV"
                except Exception:
                    pass
            out.append(f"{label} {v}")
    return " | ".join(out)


def _parse_choices(camcfg, path):
    if not camcfg:
        return None
    d = camcfg.get(path) or {}
    ch = d.get("choices") or []
    labels = []
    for c in ch:
        m = re.match(r"^\s*\d+\s+(.*)$", str(c))
        labels.append((m.group(1) if m else str(c)).strip())
    labels = [x for x in labels if x]
    return labels or None


def _fit_choice(path, val, camcfg, fallback=None):
    """把 val 适配到相机实际支持的选项。"""
    if val is None:
        return fallback
    labels = _parse_choices(camcfg, path)
    if not labels:
        return str(val)
    sval = str(val)
    for x in labels:
        if x.lower() == sval.lower():
            return x
    # numeric nearest (aperture / iso / ec)
    try:
        fv = float(sval)
        nums = []
        for x in labels:
            try:
                nums.append((float(x), x))
            except Exception:
                pass
        if nums:
            return min(nums, key=lambda t: abs(t[0] - fv))[1]
    except Exception:
        pass
    # shooter speed style normalization e.g. "1/500"
    return fallback if fallback is not None else sval


def _nearest_iso(v):
    try:
        v = float(v)
    except Exception:
        return 800
    return min(ISO_STEPS, key=lambda x: abs(x - v))


def _next_iso(v, step=1):
    try:
        idx = ISO_STEPS.index(_nearest_iso(v))
    except Exception:
        idx = 9
    idx = max(0, min(len(ISO_STEPS) - 1, idx + step))
    return ISO_STEPS[idx]


def _nearest_ec(v):
    return min(EC_STEPS, key=lambda x: abs(x - v))


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))

