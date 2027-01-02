#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""摄影大师智能体 (Photography Master Agent)

把摄影大师的知识体系（亚当斯区域系统、卡蒂埃-布列松决定性瞬间、
卡什肖像用光、罗威尔风光、萨尔加多叙事……）与实时图像分析结合：
  * analyze()     分析画面曝光/对焦/构图/色彩/光线，识别场景
  * recommend()   按场景与现场光线给出可直接写入相机的参数方案
  * critique()    对成片做大师级评分、点评与可执行的改进建议
  * grade_image() 按场景做克制的大师调色（保留原片，另存 _master）
  * ask_llm()     可选：接入外部 LLM（OpenAI 兼容接口或本地命令）做深度点评

纯离线可用（不依赖网络/大模型）；cv2、numpy、PIL 缺失时自动降级。
命令行: python3 master.py 图片1 [图片2 ...] [--grade]
"""
import os
import re
import sys
import json
import math
import time
import subprocess
import urllib.request

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None

DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(DIR, "models")

# ---------------------------------------------------------------------------
# 场景
# ---------------------------------------------------------------------------
SCENES = {
    "auto": "自动识别",
    "portrait": "人像",
    "landscape": "风光",
    "night": "夜景",
    "indoor": "室内/暗光",
    "backlit": "逆光",
    "action": "运动抓拍",
    "macro": "微距/静物",
    "street": "街拍/纪实",
    "general": "通用",
}
SCENE_UI = {v: k for k, v in SCENES.items()}

# ---------------------------------------------------------------------------
# 大师知识库
# ---------------------------------------------------------------------------
MASTERS = {
    "adams": {
        "name": "安塞尔·亚当斯 Ansel Adams",
        "school": "区域系统 / 大画幅风光",
        "lesson": "预先把画面从黑到白分成十个区域，曝光时保住高光、让暗部留有余地，再在后期把影调放到该在的位置。",
        "quote": "我们不只是用相机拍照，我们带到摄影中去的是所有我们读过的书、看过的电影、听过的音乐。",
    },
    "bresson": {
        "name": "亨利·卡蒂埃-布列松 Henri Cartier-Bresson",
        "school": "决定性瞬间 / 几何构图",
        "lesson": "先看背景与几何结构，再等待人或光线走进恰好的位置；按下快门的瞬间要同时满足形式与情绪。",
        "quote": "你的前一万张照片都是你最差的照片。",
    },
    "karsh": {
        "name": "优素福·卡什 Yousuf Karsh",
        "school": "经典肖像 / 伦勃朗光",
        "lesson": "让主体占满画面，用一只主光塑造面部立体感，另一侧留一点阴影；眼睛必须有光，对焦永远在眼睛上。",
        "quote": "摄影中最重要的是光，其次是光，第三还是光。",
    },
    "mccurry": {
        "name": "史蒂夫·麦凯瑞 Steve McCurry",
        "school": "人文色彩 / 眼神与色彩对比",
        "lesson": "用一块鲜明色彩或一双眼睛做视觉锚点，其余颜色退为陪衬；人物与环境要互相讲述。",
        "quote": "对我而言，摄影就是不断寻找那些值得被记住的瞬间。",
    },
    "rowell": {
        "name": "盖伦·罗威尔 Galen Rowell",
        "school": "自然风光 / 黄金时刻",
        "lesson": "风光摄影的成败一半在光线：日出日落前后二十分钟的侧逆光最有层次；用前景、中景、远景建立纵深。",
        "quote": "你可以用技巧弥补器材，却无法弥补不在现场。",
    },
    "salgado": {
        "name": "塞巴斯蒂昂·萨尔加多 Sebastião Salgado",
        "school": "纪实叙事 / 光影秩序",
        "lesson": "画面要有秩序与层次：一个明确主体、清晰的前后景关系；先理解人的处境，再决定按不按快门。",
        "quote": "摄影是一种语言，它让我能够讲述我所看到的世界。",
    },
    "maier": {
        "name": "薇薇安·迈尔 Vivian Maier",
        "school": "街头观察 / 自我与直觉",
        "lesson": "在寻常街角保持敏锐，用直觉抓住有趣的并置与光影；不要错过生活中的小戏剧。",
        "quote": "我只是一个拿着相机的观察者。",
    },
}

SCENE_MASTER = {
    "portrait": "karsh",
    "landscape": "rowell",
    "night": "adams",
    "indoor": "adams",
    "backlit": "adams",
    "action": "bresson",
    "macro": "adams",
    "street": "bresson",
    "general": "bresson",
    "auto": "rowell",
}

SCENE_LESSON = {
    "portrait": "先保住眼神光，再谈一切；对焦在眼睛，背景尽量干净，主体占到画面的 1/4～1/2。",
    "landscape": "用三分法安排地平线，找前景→中景→远景的纵深；f/8～f/11 保证景深，提前到现场等光。",
    "night": "用三脚架 + 低 ISO + 长曝光换取干净画质；对准高光测光，宁可暗一点也别溢出。",
    "indoor": "室内暗光优先稳住相机：大光圈、提高 ISO，快门不低于 1/60；利用窗光或灯光的侧光塑形。",
    "backlit": "对脸部点测光并加曝光补偿，必要时补光或拍包围曝光 HDR；保护高光轮廓的同时留住面部细节。",
    "action": "先预判动作高潮，用高速快门（≥1/500）和连续对焦；给运动方向留出前方空间。",
    "macro": "近摄景深极浅，用小光圈并精确对焦在最重要的细节/眼睛上；稳住相机、避免微风扰动。",
    "street": "先构图后等待：看好前景与背景的几何关系，等人或光进入决定性位置再按快门。",
    "general": "问自己：主体是什么？什么在干扰它？靠近一步或换个角度，让画面更简洁有力。",
}

SCENE_NAMES = {k: v for k, v in SCENES.items()}

# ---------------------------------------------------------------------------
# 相机参数选项（默认值，可在运行时用相机实际选项校准）
# ---------------------------------------------------------------------------
ISO_STEPS = [100, 125, 160, 200, 250, 320, 400, 500, 640, 800,
             1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6400]
APERTURE_STEPS = ["4", "4.5", "5", "5.6", "6.3", "7.1", "8", "9", "10", "11",
                  "13", "14", "16", "18", "20", "22"]
EC_STEPS = [-2.0, -1.6, -1.3, -1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0, 1.3, 1.6, 2.0]
SHUTTER_FAST = ["1/8000", "1/6400", "1/5000", "1/4000", "1/3200", "1/2500",
                "1/2000", "1/1600", "1/1250", "1/1000", "1/800", "1/640",
                "1/500", "1/400", "1/320", "1/250", "1/200", "1/160",
                "1/125", "1/100", "1/80", "1/60", "1/50", "1/40", "1/30",
                "1/25", "1/20", "1/15", "1/13", "1/10", "1/8", "1/6",
                "1/5", "1/4", "0.3", "0.4", "0.5", "0.6", "0.8", "1", "1.3",
                "1.6", "2", "2.5", "3.2", "4", "5", "6", "8", "10", "13",
                "15", "20", "25", "30"]

# 拍摄设置写入顺序（模式与快门有依赖）
SETTING_ORDER = [
    "/main/capturesettings/autoexposuremode",
    "/main/capturesettings/meteringmode",
    "/main/capturesettings/aperture",
    "/main/imgsettings/iso",
    "/main/capturesettings/shutterspeed",
    "/main/capturesettings/exposurecompensation",
    "/main/imgsettings/whitebalance",
    "/main/capturesettings/picturestyle",
    "/main/capturesettings/focusmode",
    "/main/capturesettings/drivemode",
]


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


# ---------------------------------------------------------------------------
# 参数方案（Master Recipe）
# ---------------------------------------------------------------------------
def recommend(scene, m=None, camcfg=None, cur=None):
    """根据场景 + 现场分析 + 相机实际选项，生成可直接写入 gphoto2 的参数方案。"""
    m = m or {}
    cur = cur or {}
    if scene in (None, "auto"):
        scene = classify_scene(m)
    mean = m.get("mean", 110)
    hi_mean = m.get("hi_mean", 160)
    clip = m.get("clip_hi", 0.0)
    warm = m.get("warm", 0.0)
    contrast = m.get("contrast", 100)
    dark = (hi_mean < 132) or (mean < 78)
    very_dark = (hi_mean < 112) or (mean < 58)
    bright = (mean > 145) or (hi_mean > 215)

    # 当前实时曝光是否已经不错（预览反映的是当前相机参数）
    exp_ok = (clip <= 1.0 and 112 <= hi_mean <= 205)
    try:
        cur_ec = float(cur.get("ec"))
    except Exception:
        cur_ec = None
    if exp_ok and cur_ec is not None and scene not in ("night",):
        ec = cur_ec
    else:
        # 曝光补偿（基于当前实时画面）
        ec = 0.0
        if clip > 2.0 or hi_mean > 210:
            ec = -0.7
        elif clip > 0.8 or hi_mean > 200:
            ec = -0.3
        elif hi_mean < 110 or mean < 60:
            ec = 0.7
        elif hi_mean < 130 or mean < 80:
            ec = 0.3

    bracket = False
    tripod = False
    aperture = "4"
    iso = 400
    mode = "AV"
    metering = "Evaluative"
    wb = "Auto"
    style = "Neutral"
    focus = "One Shot"
    drive = "Single"
    shutter = None
    min_shutter = 1 / 80.0
    max_iso = 3200
    notes = []

    if scene == "portrait":
        iso = 3200 if very_dark else (1600 if dark else (200 if bright else 400))
        aperture = "4"
        style = "Portrait"
        min_shutter = 1 / 125.0
        max_iso = 3200
        notes.append("最大可用光圈 f/4 虚化背景，对焦眼睛，快门 ≥1/125 防抖")
        notes.append("用窗光/侧光塑形，找一点眼神光；背景尽量干净")
    elif scene == "landscape":
        iso = 1600 if very_dark else (400 if dark else 100)
        aperture = "8" if dark else "11"
        style = "Landscape"
        drive = "Timer 2 sec"
        wb = "Auto" if warm > 0.16 else "Daylight"
        ec = -0.3 if (bright or clip > 0.5) else 0.0
        bracket = bool(contrast > 150 or clip > 1.2)
        min_shutter = 1 / 60.0
        max_iso = 1600
        notes.append(f"f/{aperture} 保证景深，ISO 100～200 画质最干净；2 秒自拍减少机震")
        notes.append("找前景→中景→远景的层次，地平线放上/下三分线")
        if dark:
            notes.append("现场偏暗：优先用三脚架/稳定支撑，或用蓝调时刻延长曝光而不是猛拉 ISO")
        if bracket:
            notes.append("光比大：将自动拍 -1/0/+1EV 包围并合成 HDR")
    elif scene == "night":
        iso = 200 if very_dark and False else 100
        mode = "Manual"
        aperture = "8"
        shutter = "4"
        drive = "Timer 2 sec"
        style = "Standard"
        ec = 0.0
        tripod = True
        min_shutter = 4.0
        notes.append("建议三脚架：f/8、ISO 100、4 秒长曝光，用 2 秒自拍/快门线避免震动")
        notes.append("对高光（灯牌/窗户）测光，宁可略暗保留灯芯；蓝调时刻天空层次最好")
        notes.append("实际曝光时间可按现场亮度在 1～15 秒之间调整（可用 B 门）")
    elif scene == "indoor":
        iso = 3200 if very_dark else (1600 if dark else 800)
        aperture = "4"
        style = "Neutral"
        wb = "Tungsten" if warm > 0.18 else "Auto"
        max_iso = 3200
        min_shutter = 1 / 30.0
        notes.append(f"室内暗光：f/4 + ISO {iso}，优先保证快门 ≥1/30～1/60，靠墙/桌面稳定机身")
        notes.append("利用窗光/台灯侧光，避开直射顶灯；镜头防抖可再争取 1～2 档快门")
        if wb == "Tungsten":
            notes.append("画面偏暖黄：白平衡改钨丝灯，白墙与肤色更干净")
    elif scene == "backlit":
        iso = 800 if very_dark else (400 if dark else 200)
        aperture = "4"
        metering = "Spot"
        wb = "Auto"
        style = "Neutral"
        ec = 1.0 if (m.get("face_mean") or 100) < 70 else 0.7
        bracket = True
        min_shutter = 1 / 160.0
        notes.append("逆光：点测光对准脸部 +0.7～+1.0EV，或让人物转向光源")
        notes.append("用反光板/白墙/补光灯给暗侧补光；或拍 -1/0/+1EV 合成 HDR")
    elif scene == "action":
        mode = "TV"
        iso = 3200 if very_dark else (1600 if dark else (400 if bright else 800))
        aperture = "4"
        shutter = "1/1000" if bright else "1/500"
        metering = "Evaluative"
        style = "Standard"
        focus = "AI Servo"
        drive = "Continuous"
        ec = 0.0
        max_iso = 6400
        min_shutter = 1 / 500.0
        notes.append(f"快门优先 {shutter} 凝固动作，AI Servo 连续追焦 + 连拍")
        notes.append("预判动作高潮前一瞬按下快门；给运动方向留出前方空间")
    elif scene == "macro":
        iso = 1600 if very_dark else (800 if dark else 400)
        aperture = "8" if not dark else "5.6"
        metering = "Partial"
        style = "Neutral"
        drive = "Timer 2 sec"
        wb = "Auto"
        min_shutter = 1 / 125.0
        notes.append(f"f/{aperture} 保住微距景深，精确对焦在眼睛/关键细节；用 2 秒自拍或三脚架")
        notes.append("背景尽量干净，用侧光突出质感；避免风吹动主体")
    elif scene == "street":
        iso = 3200 if very_dark else (1600 if dark else (200 if bright else 400))
        aperture = "8" if bright else ("5.6" if not dark else "4")
        style = "Neutral"
        min_shutter = 1 / 250.0
        max_iso = 6400
        notes.append(f"f/{aperture} 留出景深余量，快门 ≥1/250 抓拍不糊")
        notes.append("先看好背景几何与光线，等人物走入决定性位置（布列松）")
    else:  # general
        iso = 3200 if very_dark else (1600 if dark else (200 if bright else 400))
        aperture = "5.6" if not dark else "4"
        style = "Neutral"
        min_shutter = 1 / 80.0
        notes.append("光圈 f/4～f/5.6 兼顾画质与景深；先确定主体再按快门")

    # ---- 用当前相机参数推算 ISO：保持曝光一致，同时满足安全快门 ----
    cur_sh = _parse_shutter(cur.get("shutter"))
    cur_ap = _parse_shutter(cur.get("aperture"))
    try:
        cur_iso = float(re.findall(r"\d+", str(cur.get("iso")))[0])
    except Exception:
        cur_iso = None
    use_cur_iso = False
    if (mode in ("AV",) and exp_ok and cur_sh and cur_iso and cur_ap):
        target_sh = min_shutter if min_shutter > 0 else 1 / 60.0
        # 目标快门 = 场景安全快门；若当前已更快，则可用更低 ISO 换画质
        eff_sh = min(cur_sh, target_sh) if cur_sh < target_sh else target_sh
        try:
            ap = float(aperture)
        except Exception:
            ap = cur_ap
        need = cur_iso * (cur_sh / eff_sh) * ((ap / cur_ap) ** 2)
        new_iso = _nearest_iso(_clamp(need, 100, max_iso))
        iso = new_iso
        use_cur_iso = True
        if need > max_iso:
            notes.append(f"光线偏暗：已到本场景建议 ISO 上限 {max_iso}，请稳持机身/找支撑或补光")
    elif mode in ("AV",) and cur_sh and cur_iso and scene not in ("night",):
        # 曝光不满意但仍有当前参数可参考：在安全快门下按曝光偏差修正
        target_sh = min_shutter if min_shutter > 0 else 1 / 60.0
        if cur_sh > target_sh and cur_iso < max_iso:
            try:
                ap = float(aperture)
            except Exception:
                ap = cur_ap or 4.0
            need = cur_iso * (cur_sh / target_sh) * ((ap / (cur_ap or ap)) ** 2)
            iso = _nearest_iso(_clamp(need, 100, max_iso))

    if scene == "night" and cur_sh and cur_ap:
        # 夜景若相机已在长曝光手动模式，可保留当前设置
        pass

    iso = _nearest_iso(_clamp(iso, 100, max_iso))

    settings = {
        "/main/capturesettings/autoexposuremode": mode,
        "/main/capturesettings/meteringmode": metering,
        "/main/capturesettings/focusmode": focus,
        "/main/capturesettings/drivemode": drive,
        "/main/imgsettings/whitebalance": wb,
        "/main/capturesettings/picturestyle": style,
        "/main/capturesettings/exposurecompensation": str(_nearest_ec(ec)),
        "/main/capturesettings/aperture": aperture,
        "/main/imgsettings/iso": str(iso),
    }
    if mode in ("Manual", "TV") and shutter:
        settings["/main/capturesettings/shutterspeed"] = shutter
    elif mode == "Manual":
        settings["/main/capturesettings/shutterspeed"] = "4"

    # 适配相机实际选项
    for k in list(settings.keys()):
        if k.endswith("/shutterspeed"):
            continue
        settings[k] = _fit_choice(k, settings[k], camcfg, settings[k])
    # 若相机不支持所选模式（极少见），退回 AV
    try:
        mode_choices = _parse_choices(camcfg, "/main/capturesettings/autoexposuremode")
        if mode_choices and settings["/main/capturesettings/autoexposuremode"] not in mode_choices:
            settings["/main/capturesettings/autoexposuremode"] = _fit_choice(
                "/main/capturesettings/autoexposuremode", "AV", camcfg, "AV")
    except Exception:
        pass
    if settings.get("/main/capturesettings/autoexposuremode") not in ("Manual", "TV"):
        settings.pop("/main/capturesettings/shutterspeed", None)

    mk = SCENE_MASTER.get(scene, "bresson")
    return {
        "scene": scene,
        "scene_name": SCENES.get(scene, scene),
        "settings": settings,
        "notes": notes,
        "master": MASTERS[mk],
        "lesson": SCENE_LESSON.get(scene, SCENE_LESSON["general"]),
        "bracket": bracket,
        "tripod": tripod,
        "grade": scene if scene in ("portrait", "landscape", "night", "backlit", "indoor", "macro", "street") else "standard",
        "formatted": fmt_settings(settings),
    }


def tune_after_shot(analysis, exif, scene, current_settings=None, camcfg=None):
    """成片闭环调参：返回 {gphoto路径: 新值} 与原因列表。"""
    changes = {}
    reasons = []
    if not analysis:
        return changes, reasons
    m = analysis.get("metrics", {})
    cur = dict(current_settings or {})
    exif = exif or {}
    mode = str(cur.get("/main/capturesettings/autoexposuremode") or "AV")
    is_manual = mode.lower() == "manual"
    lowkey = scene == "night"

    def cur_num(path, default):
        try:
            v = cur.get(path, exif.get(path.split("/")[-1], default))
            return float(v)
        except Exception:
            return default

    # --- 曝光补偿 ---
    ec = cur_num("/main/capturesettings/exposurecompensation", 0.0)
    new_ec = ec
    clip = m.get("clip_hi", 0.0)
    hi = m.get("hi_mean", 160)
    mean = m.get("mean", 110)
    if clip > 2.0 or (hi > 205 and not lowkey):
        new_ec = _nearest_ec(ec - 0.3 if clip < 4 else ec - 0.6)
    elif clip > 0.8 or (hi > 198 and not lowkey):
        new_ec = _nearest_ec(ec - 0.3)
    elif (hi < 112 or mean < 60) and not lowkey:
        new_ec = _nearest_ec(ec + 0.3 if hi > 95 else ec + 0.7)
    elif hi < 130 and not lowkey:
        new_ec = _nearest_ec(ec + 0.3)
    if abs(new_ec - ec) > 1e-6 and not is_manual:
        val = _fit_choice("/main/capturesettings/exposurecompensation", str(new_ec), camcfg, str(new_ec))
        changes["/main/capturesettings/exposurecompensation"] = val
        reasons.append(f"曝光补偿 {ec:+.1f}→{new_ec:+.1f} EV")
        cur["/main/capturesettings/exposurecompensation"] = val

    # --- ISO / 快门 ---
    iso = int(cur_num("/main/imgsettings/iso", 800))
    new_iso = iso
    sharp = m.get("sharp", 0.0)
    fsharp = m.get("face_sharp", sharp) if m.get("face_found") else sharp
    sh = _parse_shutter(exif.get("ExposureTime"))
    target_sh = {
        "portrait": 1 / 125.0, "landscape": 1 / 60.0, "night": 4.0,
        "indoor": 1 / 60.0, "backlit": 1 / 160.0, "action": 1 / 500.0,
        "macro": 1 / 125.0, "street": 1 / 250.0, "general": 1 / 80.0,
    }.get(scene, 1 / 80.0)
    max_iso = {"portrait": 3200, "indoor": 6400, "action": 6400,
               "street": 6400, "night": 800}.get(scene, 6400)

    if sharp < 22 and fsharp < 25:
        reasons.append(f"清晰度不足({fsharp:.1f})")
        if scene == "night" and is_manual:
            # 夜景不稳：缩短快门
            pass
        elif sh is not None and sh > target_sh * 1.1 and iso < max_iso:
            new_iso = _next_iso(iso, 1)
            if scene in ("action",):
                new_iso = _next_iso(new_iso, 1)
        elif mode in ("Manual", "TV"):
            pass
        elif iso < max_iso:
            new_iso = _next_iso(iso, 1)
    elif sh is not None:
        if sh > target_sh * 1.3 and iso < max_iso and scene not in ("night", "action"):
            # 快门偏慢，提高 ISO 保证清晰
            need = iso * (sh / target_sh)
            cand = _nearest_iso(min(max_iso, need))
            if cand > iso:
                new_iso = cand
                reasons.append(f"快门 {_fmt_shutter(sh)} 偏慢→提高 ISO 提速")
        elif (clip <= 0.8 and 130 <= hi <= 200 and sh < target_sh * 0.35
              and iso > 200 and scene not in ("night",)):
            cand = _nearest_iso(max(100, iso * (sh / target_sh)))
            if cand < iso:
                new_iso = cand
                reasons.append(f"快门有富余→ISO {iso}→{cand} 降噪")

    if new_iso != iso:
        val = _fit_choice("/main/imgsettings/iso", str(new_iso), camcfg, str(new_iso))
        changes["/main/imgsettings/iso"] = val
        reasons.append(f"ISO {iso}→{new_iso}")
        cur["/main/imgsettings/iso"] = val

    # 全手动时如果曝光偏暗/亮，也可微调快门（仅当给出明确方向）
    if is_manual and mode.lower() == "manual":
        if clip > 2.5 and exif.get("ExposureTime"):
            cur_sh = _parse_shutter(exif.get("ExposureTime"))
            if cur_sh:
                slower = cur_sh / 1.5
                val = min(SHUTTER_FAST, key=lambda s: abs((_parse_shutter(s) or 0) - slower))
                changes["/main/capturesettings/shutterspeed"] = val
                reasons.append(f"夜景高光溢出→快门 {_fmt_shutter(cur_sh)}→{val}")
        elif (hi < 105 or mean < 45) and scene == "night" and exif.get("ExposureTime"):
            cur_sh = _parse_shutter(exif.get("ExposureTime"))
            if cur_sh and cur_sh < 25:
                faster = cur_sh * 1.6
                val = min(SHUTTER_FAST, key=lambda s: abs((_parse_shutter(s) or 0) - faster))
                changes["/main/capturesettings/shutterspeed"] = val
                reasons.append(f"夜景偏暗→快门 {_fmt_shutter(cur_sh)}→{val}")

    return changes, reasons


def good_enough(analysis, scene):
    if not analysis:
        return False
    m = analysis.get("metrics", {})
    sharp = m.get("face_sharp", m.get("sharp", 0)) if m.get("face_found") else m.get("sharp", 0)
    clip = m.get("clip_hi", 0.0)
    hi = m.get("hi_mean", 160)
    if scene == "night":
        return sharp >= 16 and clip <= 2.0 and 65 <= hi <= 215
    return sharp >= 25 and clip <= 1.5 and 120 <= hi <= 210


# ---------------------------------------------------------------------------
# 成片点评
# ---------------------------------------------------------------------------
def read_exif(path):
    info = {}
    try:
        im = Image.open(path)
        ex = im.getexif()
        sub = {}
        try:
            from PIL import ExifTags
            sub = ex.get_ifd(ExifTags.IFD.Exif)
            tags = {ExifTags.TAGS.get(k, k): v for k, v in sub.items()}
        except Exception:
            tags = {}
        info["ExposureTime"] = tags.get("ExposureTime")
        info["FNumber"] = tags.get("FNumber")
        iso = tags.get("ISOSpeedRatings") or tags.get("ISOSpeed")
        if isinstance(iso, (tuple, list)):
            iso = iso[0]
        try:
            info["ISO"] = float(iso) if iso is not None else None
        except Exception:
            info["ISO"] = None
        fl = tags.get("FocalLength")
        try:
            info["FocalLength"] = float(fl) if fl is not None else None
        except Exception:
            info["FocalLength"] = None
        info["ExposureBiasValue"] = tags.get("ExposureBiasValue")
        info["Width"], info["Height"] = im.size
    except Exception:
        pass
    return info


def critique(img, exif=None, override=None, llm=False):
    """对一张照片做完整分析 + 大师点评文本。"""
    if isinstance(img, (str, os.PathLike)) and exif is None:
        exif = read_exif(img)
    res = analyze(img, exif=exif, override=override)
    m = res.get("metrics", {})
    s = res.get("scores", {})
    res["exif"] = exif or {}
    lines = []
    lines.append(f"场景识别：{res['scene_name']}　综合评分：{res['total']:.0f}/100　等级：{res['grade']}")
    lines.append(f"曝光 {s.get('exposure', 0):.0f}/30 · 对焦 {s.get('focus', 0):.0f}/25 · "
                 f"构图 {s.get('composition', 0):.0f}/20 · 色彩 {s.get('color', 0):.0f}/15 · "
                 f"表现力 {s.get('impact', 0):.0f}/10")
    ex = exif or {}
    if ex.get("ExposureTime") or ex.get("FNumber") or ex.get("ISO"):
        sh = _parse_shutter(ex.get("ExposureTime"))
        ap = ex.get("FNumber")
        iso = ex.get("ISO")
        fl = ex.get("FocalLength")
        parts = []
        if sh is not None:
            parts.append(f"快门 {_fmt_shutter(sh)}")
        if ap:
            parts.append(f"f/{float(ap):g}")
        if iso:
            parts.append(f"ISO {int(float(iso))}")
        if fl:
            parts.append(f"{float(fl):.0f}mm")
        if parts:
            lines.append("拍摄参数：" + " · ".join(parts))
    lines.append("画面数据：亮部均值 %.0f，高光溢出 %.1f%%，对比度 %.0f，清晰度 %.1f%s" % (
        m.get("hi_mean", 0), m.get("clip_hi", 0), m.get("contrast", 0), m.get("sharp", 0),
        ("，面部清晰度 %.1f" % m.get("face_sharp", 0)) if m.get("face_found") else ""))
    if res.get("highlights"):
        lines.append("【亮点】" + "；".join(res["highlights"]))
    tips = [h["text"] for h in res.get("hints", []) if h.get("level") != "master"][:4]
    if tips:
        lines.append("【提升建议】")
        for i, t in enumerate(tips, 1):
            lines.append(f"  {i}. {t}")
    mk = res.get("master", {})
    lines.append(f"【大师心法 · {mk.get('name', '')}】{mk.get('lesson', '')}")
    lines.append(f"“{mk.get('quote', '')}”")
    res["critique"] = "\n".join(lines)
    if llm:
        txt = ask_llm(_llm_prompt(res, lines))
        if txt:
            res["ai_commentary"] = txt
            res["critique"] += "\n\n【AI 摄影大师补充点评】\n" + txt
    return res


def _llm_prompt(res, lines):
    m = res.get("metrics", {})
    return (
        "你是一位摄影大师（熟悉亚当斯区域系统、卡蒂埃-布列松决定性瞬间、卡什肖像用光）。"
        "请用简洁、具体、可执行的中文点评这张照片，指出 1 个亮点和 2 条最重要的改进建议，"
        "并结合拍摄参数给出曝光/构图/光线建议，不超过 250 字，不要客套。\n\n"
        "分析数据：\n" + "\n".join(lines) + "\n指标：" + json.dumps({
            "mean": m.get("mean"), "hi_mean": m.get("hi_mean"), "clip_hi": m.get("clip_hi"),
            "sharp": m.get("sharp"), "face_sharp": m.get("face_sharp"),
            "tilt": m.get("tilt"), "thirds_ok": m.get("thirds_ok"),
            "face_found": m.get("face_found"), "backlight_ratio": m.get("backlight_ratio"),
            "warm": m.get("warm"), "sat": m.get("sat"),
        }, ensure_ascii=False)
    )


def save_report(res, path):
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(res.get("critique", "") + "\n")
            if res.get("ai_commentary"):
                f.write("\n【AI 摄影大师补充点评】\n" + res["ai_commentary"] + "\n")
        return path
    except Exception:
        return None


def ask_llm(prompt, timeout=30):
    """可选外部大模型：MASTER_LLM_URL + MASTER_LLM_MODEL（OpenAI 兼容），或 MASTER_LLM_CMD。"""
    url = os.environ.get("MASTER_LLM_URL", "").strip()
    model = os.environ.get("MASTER_LLM_MODEL", "").strip()
    cmd = os.environ.get("MASTER_LLM_CMD", "").strip()
    if url and model:
        try:
            key = os.environ.get("MASTER_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
            body = json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.5,
            }).encode("utf-8")
            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = "Bearer " + key
            endpoint = url if url.endswith("/chat/completions") else url.rstrip("/") + "/chat/completions"
            req = urllib.request.Request(endpoint, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            return data["choices"][0]["message"]["content"].strip()
        except Exception:
            return None
    if cmd:
        try:
            p = subprocess.run(cmd, shell=True, input=prompt.encode("utf-8"),
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               timeout=timeout)
            out = p.stdout.decode("utf-8", "ignore").strip()
            return out or None
        except Exception:
            return None
    return None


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


# ---------------------------------------------------------------------------
# 命令行自测
# ---------------------------------------------------------------------------
def _cli():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    do_grade = "--grade" in sys.argv
    if not args:
        print("用法: python3 master.py <图片...> [--grade]")
        return
    for p in args:
        res = critique(p)
        print("=" * 70)
        print(os.path.basename(p))
        print(res["critique"])
        if do_grade:
            prof = res.get("scene", "standard")
            outp = grade_file(p, prof if prof in GRADE_PROFILES else "standard")
            print("调色输出:", outp)


if __name__ == "__main__":
    _cli()
