# -*- coding: utf-8 -*-
"""gphoto2 调用、相机参数解析与照片文件工具。"""
import os
import re
import subprocess


def run_cmd(args, timeout=30, cwd=None):
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout, cwd=cwd)
        return p.returncode, p.stdout.decode("utf-8", "ignore")
    except subprocess.TimeoutExpired as e:
        out = e.stdout or b""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "ignore")
        return 124, out + "\nTIMEOUT"
    except Exception as e:
        return 127, str(e)


def parse_camera_config_output(out):
    cfg = {}
    cur = None
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("/main/"):
            cur = s
            cfg[cur] = {"current": None, "choices": []}
        elif cur and s.startswith("Current: "):
            cfg[cur]["current"] = s[len("Current: "):]
        elif cur and s.startswith("Choice: "):
            cfg[cur]["choices"].append(s[len("Choice: "):])
        elif s == "END":
            cur = None
    return cfg


def read_camera_config():
    rc, out = run_cmd(["gphoto2", "--list-all-config"], timeout=25)
    return parse_camera_config_output(out)


def read_camera_info():
    cfg = read_camera_config()

    def cur(path):
        v = cfg.get(path, {}).get("current")
        return None if v is None else v.strip()

    info = {
        "iso": cur("/main/imgsettings/iso"),
        "whitebalance": cur("/main/imgsettings/whitebalance"),
        "ec": cur("/main/capturesettings/exposurecompensation"),
        "focusmode": cur("/main/capturesettings/focusmode"),
        "mode": cur("/main/capturesettings/autoexposuremode"),
        "shutter": cur("/main/capturesettings/shutterspeed"),
        "aperture": cur("/main/capturesettings/aperture"),
        "metering": cur("/main/capturesettings/meteringmode"),
        "format": cur("/main/imgsettings/imageformat"),
        "drive": cur("/main/capturesettings/drivemode"),
        "style": cur("/main/capturesettings/picturestyle"),
        "lens": cur("/main/status/lensname") or "",
        "battery_raw": cur("/main/status/batterylevel") or "",
        "shots": cur("/main/status/availableshots"),
    }
    m = re.search(r"(\d+)", info["battery_raw"])
    info["battery"] = int(m.group(1)) if m else None
    try:
        info["shots"] = int(info["shots"]) if info["shots"] is not None else None
    except Exception:
        info["shots"] = None
    try:
        rc, out = run_cmd(["gphoto2", "--summary"], timeout=15)
        m = re.search(r"Free Space \(Bytes\):\s*(\d+)", out)
        info["free_gb"] = round(int(m.group(1)) / (1024 ** 3), 1) if m else None
    except Exception:
        info["free_gb"] = None
    return info, cfg


def parse_card_files(out):
    folder = None
    rows = []
    for line in out.splitlines():
        s = line.strip()
        m = re.search(r"(/store_[^”\"“'\s]+)", s)
        if m:
            folder = m.group(1).strip().rstrip("'\".")
        m = re.match(r"#\d+\s+(\S+)", s)
        if m:
            name = m.group(1)
            full = (folder.rstrip("/") + "/" + name) if folder else name
            rows.append((name, full))
    return rows


def photo_key(path):
    b = os.path.basename(path)
    m = re.match(r"IMG_(\d+)", b)
    if m:
        return (0, int(m.group(1)), b)
    m = re.search(r"(\d{8}_\d{6})", b)
    if m:
        return (1, m.group(1), b)
    return (2, b, b)
