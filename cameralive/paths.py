# -*- coding: utf-8 -*-
"""可配置路径与配置文件读写。

优先读取环境变量，未设置时使用项目目录与用户目录，避免写死具体用户名或主目录：
  CAMERA_LIVE_HOME       项目根目录（默认本包上一级目录）
  CAMERA_LIVE_MODELS     OpenCV 模型目录
  CAMERA_LIVE_CONFIG     配置文件路径
  CAMERA_LIVE_STATE_DIR  日志/状态目录
  CAMERA_LIVE_OUTDIR     默认输出目录（默认 ~/图片/DslrDashboard）
  CAMERA_LIVE_LVSTREAM   lvstream 可执行文件路径
"""
import json
import os

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))


def _project_dir(env=None):
    e = os.environ if env is None else env
    return os.path.abspath(os.path.expanduser(e.get("CAMERA_LIVE_HOME") or os.path.dirname(PACKAGE_DIR)))


def _state_dir(env=None):
    e = os.environ if env is None else env
    return os.path.abspath(os.path.expanduser(e.get("CAMERA_LIVE_STATE_DIR") or _project_dir(e)))


def _expand(path, env=None):
    e = os.environ if env is None else env
    path = str(path)
    if path == "~" or path.startswith("~/"):
        home = e.get("HOME") or os.path.expanduser("~")
        path = home + path[1:]
    elif path.startswith("$HOME"):
        home = e.get("HOME") or os.path.expanduser("~")
        path = home + path[len("$HOME"):]
    return os.path.abspath(path)


def default_outdir(env=None):
    e = os.environ if env is None else env
    raw = e.get("CAMERA_LIVE_OUTDIR") or os.path.join("~", "图片", "DslrDashboard")
    return _expand(raw, e)


def config_path(env=None):
    e = os.environ if env is None else env
    return os.path.abspath(os.path.expanduser(e.get("CAMERA_LIVE_CONFIG") or os.path.join(_project_dir(e), "config.json")))


def models_dir(env=None):
    e = os.environ if env is None else env
    return os.path.abspath(os.path.expanduser(e.get("CAMERA_LIVE_MODELS") or os.path.join(_project_dir(e), "models")))


def lvstream_bin(env=None):
    e = os.environ if env is None else env
    return os.path.abspath(os.path.expanduser(e.get("CAMERA_LIVE_LVSTREAM") or os.path.join(_project_dir(e), "lvstream")))


def lvstream_log(env=None):
    e = os.environ if env is None else env
    return os.path.join(_state_dir(e), "lvstream.log")


def state_file(name, env=None):
    return os.path.join(_state_dir(env), name)


APP_DIR = _project_dir()
STATE_DIR = _state_dir()
MODELS_DIR = models_dir()
CONFIG_PATH = config_path()
DEFAULT_OUT = default_outdir()
LVSTREAM_BIN = lvstream_bin()
LVSTREAM_LOG = lvstream_log()

DEFAULT_CFG = {
    "iso": "2000", "aperture": "4", "ec": "0.3", "focusmode": "One Shot",
    "whitebalance": "Auto", "delay": "5 秒", "interval": "60 秒", "count": "无限",
    "id_spec": "关闭", "id_bg": "原图", "outdir": DEFAULT_OUT, "histogram": True,
    "mode": "AV", "shutter": "auto", "metering": "Evaluative",
    "format": "L", "drive": "Single", "style": "Neutral",
    "zoom": "1x", "id_face_auto": True, "bulb_secs": 60,
    "master_live": True, "master_grid": True, "master_grade": True,
    "master_hdr": True, "master_scene": "自动识别",
}


def load_config(path=None, defaults=None):
    cfg = dict(DEFAULT_CFG if defaults is None else defaults)
    p = path or config_path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update(data)
    except Exception:
        pass
    cfg["outdir"] = os.path.abspath(os.path.expanduser(
        (cfg.get("outdir") or default_outdir()).replace("$HOME", os.path.expanduser("~"))))
    return cfg


def save_config(cfg, path=None):
    p = path or config_path()
    d = os.path.dirname(p) or "."
    os.makedirs(d, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def ensure_runtime_dirs(outdir=None):
    for d in (STATE_DIR, outdir or DEFAULT_OUT):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
