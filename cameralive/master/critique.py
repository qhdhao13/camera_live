# -*- coding: utf-8 -*-
"""成片点评、EXIF 读取、报告保存与可选 LLM 接口。"""
import json
import os
import subprocess
import urllib.request

from PIL import Image

from .analysis import analyze
from .utils import _fmt_shutter, _parse_shutter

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
        try:
            im.close()
        except Exception:
            pass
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

