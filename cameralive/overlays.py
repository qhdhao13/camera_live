# -*- coding: utf-8 -*-
"""预览叠加层绘制：大师信息、三分线、证件照参考框、人脸框、直方图。"""
import math
import os

from PIL import Image, ImageDraw, ImageFont

_FONT_CACHE = {}
_FONT_CANDIDATES = (
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
     "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    ("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
     "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
)


def cjk_font(size, bold=False):
    key = (int(size), bool(bold))
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    f = None
    env_font = os.environ.get("CAMERA_LIVE_CJK_FONT")
    candidates = ([env_font] if env_font else []) + [
        pair[1 if bold else 0] for pair in _FONT_CANDIDATES
    ]
    for p in candidates:
        if p and os.path.exists(p):
            try:
                f = ImageFont.truetype(p, int(size))
                break
            except Exception:
                pass
    if f is None:
        f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def build_master_overlay_layer(size, res, grid=True, grid_only=False, font_fn=None):
    """只绘制叠加层，便于按分析结果/尺寸缓存，避免每帧重新排版文字。"""
    w, h = size
    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    if grid:
        for i in (1, 2):
            x = w * i // 3
            y = h * i // 3
            d.line([(x, 0), (x, h)], fill=(255, 255, 255, 52), width=1)
            d.line([(0, y), (w, y)], fill=(255, 255, 255, 52), width=1)
        for fx in (1 / 3.0, 2 / 3.0):
            for fy in (1 / 3.0, 2 / 3.0):
                cx, cy = int(w * fx), int(h * fy)
                d.line([(cx - 6, cy), (cx + 6, cy)], fill=(255, 215, 0, 130), width=1)
                d.line([(cx, cy - 6), (cx, cy + 6)], fill=(255, 215, 0, 130), width=1)
    if grid_only:
        return ov
    res = res or {}
    font_fn = font_fn or cjk_font
    m = res.get("metrics", {})
    fb = m.get("face_box")
    if fb:
        x0 = fb[0] * w
        y0 = fb[1] * h
        x1 = (fb[0] + fb[2]) * w
        y1 = (fb[1] + fb[3]) * h
        d.rectangle([x0, y0, x1, y1], outline=(255, 215, 0, 210), width=2)
        ey = y0 + (y1 - y0) * 0.38
        d.line([(x0, ey), (x1, ey)], fill=(0, 255, 150, 150), width=1)
    if m.get("horizon_found"):
        tilt = float(m.get("tilt", 0) or 0)
        cx = w // 2
        cy = 36
        half = 54
        if abs(tilt) < 1.0:
            col = (80, 255, 120, 220)
        elif abs(tilt) < 2.5:
            col = (255, 215, 0, 230)
        else:
            col = (255, 110, 80, 240)
        d.line([(cx - half, cy), (cx + half, cy)], fill=(255, 255, 255, 110), width=1)
        a = math.radians(tilt)
        dx = half * math.cos(a)
        dy = half * math.sin(a)
        d.line([(cx - dx, cy - dy), (cx + dx, cy + dy)], fill=col, width=3)
        f12 = font_fn(12)
        txt = f"水平 {tilt:+.1f}°"
        tw = d.textlength(txt, font=f12)
        d.text((cx - tw / 2.0, cy + 8), txt, fill=col, font=f12)
    f_b = font_fn(14, True)
    f_s = font_fn(12)
    scene = res.get("scene_name", "—")
    total = float(res.get("total", 0) or 0)
    grade = res.get("grade", "—")
    gcol = {"S": (255, 215, 0, 255), "A": (120, 255, 150, 255),
            "B": (150, 210, 255, 255), "C": (255, 200, 120, 255),
            "D": (255, 120, 120, 255)}.get(grade, (220, 220, 220, 255))
    line1 = f"{scene}  {total:.0f}分"
    line2 = f"等级 {grade}"
    bw = int(d.textlength(line1, font=f_b)) + int(d.textlength(line2, font=f_s)) + 34
    d.rounded_rectangle([10, 10, 10 + bw, 52], radius=6,
                        fill=(0, 0, 0, 155), outline=gcol, width=1)
    d.text((18, 15), line1, fill=(255, 255, 255, 245), font=f_b)
    d.text((18 + bw - int(d.textlength(line2, font=f_s)) - 10, 30),
           line2, fill=gcol, font=f_s)
    hints = res.get("hints") or []
    tips = [hh for hh in hints if hh.get("level") in ("warn", "tip")][:2]
    if not tips:
        tips = [hh for hh in hints if hh.get("level") == "master"][:1]
    if tips:
        f_h = font_fn(13)
        maxw = w - 52
        lines = []
        for hh in tips:
            prefix = "⚠ " if hh.get("level") == "warn" else (
                "✦ " if hh.get("level") == "master" else "▸ ")
            txt = prefix + hh.get("text", "")
            cur = ""
            for ch in txt:
                if d.textlength(cur + ch, font=f_h) > maxw:
                    lines.append(cur)
                    cur = ch
                else:
                    cur += ch
            if cur:
                lines.append(cur)
            if len(lines) >= 3:
                break
        lines = lines[:3]
        if lines:
            lh = 21
            bh = 12 + len(lines) * lh
            y0 = h - bh - 10
            d.rounded_rectangle([12, y0, w - 12, h - 10], radius=8,
                                fill=(0, 0, 0, 165))
            yy = y0 + 6
            for ln in lines:
                if ln.startswith("⚠"):
                    c2 = (255, 190, 110, 255)
                elif ln.startswith("✦"):
                    c2 = (255, 225, 150, 255)
                else:
                    c2 = (190, 235, 255, 255)
                d.text((20, yy), ln, fill=c2, font=f_h)
                yy += lh
    return ov


def draw_master_overlay(im, res, grid=True, grid_only=False, font_fn=None):
    try:
        layer = build_master_overlay_layer(im.size, res, grid=grid,
                                           grid_only=grid_only, font_fn=font_fn)
        return Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB")
    except Exception:
        return im


class OverlayCache:
    """缓存静态叠加层（按 key 失效），每帧只做一次 alpha_composite。"""

    def __init__(self):
        self._key = None
        self._layer = None

    def clear(self):
        self._key = None
        self._layer = None

    def get_layer(self, key, size, builder):
        if key != self._key or self._layer is None or self._layer.size != size:
            self._layer = builder(size)
            self._key = key
        return self._layer

    def composite(self, im, key, builder):
        layer = self.get_layer(key, im.size, builder)
        return Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB")


def draw_guide(im, norm):
    if not norm:
        return im
    try:
        w, h = im.size
        x0 = int(norm[0] * w); y0 = int(norm[1] * h)
        x1 = int(norm[2] * w); y1 = int(norm[3] * h)
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        dim = (0, 0, 0, 115)
        d.rectangle([0, 0, w, y0], fill=dim)
        d.rectangle([0, y1, w, h], fill=dim)
        d.rectangle([0, y0, x0, y1], fill=dim)
        d.rectangle([x1, y0, w, y1], fill=dim)
        d.rectangle([x0, y0, x1, y1], outline=(255, 215, 0, 255), width=3)
        cw = x1 - x0; ch = y1 - y0
        d.ellipse([x0 + int(cw * 0.25), y0 + int(ch * 0.05),
                   x0 + int(cw * 0.75), y0 + int(ch * 0.56)],
                  outline=(255, 215, 0, 190), width=2)
        ey = y0 + int(ch * 0.36)
        d.line([x0, ey, x1, ey], fill=(255, 215, 0, 160), width=1)
        return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
    except Exception:
        return im


def draw_face_box(im, fr):
    if not fr:
        return im
    try:
        w, h = im.size
        x, y, bw, bh = fr
        x0 = int(x * w); y0 = int(y * h)
        x1 = int((x + bw) * w); y1 = int((y + bh) * h)
        d = ImageDraw.Draw(im)
        d.rectangle([x0, y0, x1, y1], outline=(0, 255, 90), width=3)
        d.rectangle([x0, max(0, y0 - 16), x0 + 44, y0], fill=(0, 80, 30))
        d.text((x0 + 4, max(0, y0 - 15)), "face", fill=(255, 255, 255))
        return im
    except Exception:
        return im


def build_histogram_layer(im):
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    try:
        hist = im.convert("L").histogram()
        total = max(1, sum(hist))
        mx = math.sqrt(max(hist) or 1)
        x0, y0, x1, y1 = im.width - 230, 10, im.width - 10, 90
        d = ImageDraw.Draw(ov)
        d.rectangle([x0, y0, x1, y1], fill=(0, 0, 0, 145), outline=(210, 210, 210, 190))
        pts = []
        n = len(hist)
        for i, h in enumerate(hist):
            x = x0 + 8 + (i / (n - 1)) * (x1 - x0 - 16)
            y = y1 - 5 - (math.sqrt(h) / mx) * (y1 - y0 - 12)
            pts.append((x, y))
        d.line(pts, fill=(120, 255, 140, 235), width=1)
        clip = sum(hist[250:]) / total
        if clip > 0.005:
            d.rectangle([x1 - 46, y0 + 4, x1 - 4, y0 + 16], fill=(255, 60, 60, 200))
    except Exception:
        pass
    return ov


def draw_histogram(im):
    try:
        return Image.alpha_composite(im.convert("RGBA"), build_histogram_layer(im)).convert("RGB")
    except Exception:
        return im
