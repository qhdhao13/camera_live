#!/usr/bin/env python3
"""每 INTERVAL 秒：暂停实时取景 -> 自动对焦拍照 -> 评估画质 -> 优化参数 -> 必要时重拍 -> 恢复实时取景。

用法：
    python3 loop.py              # 每 60 秒一张，后台长期运行
    python3 loop.py --once       # 只拍一张并优化一次后退出
    AUTO_INTERVAL=10 python3 loop.py   # 自定义间隔秒数（默认 60）
停止：touch auto_stop 或 kill $(cat auto_shoot.pid)
"""
import os, sys, time, json, subprocess, glob, signal, shutil, math
from PIL import Image, ExifTags
import numpy as np

from cameralive.paths import APP_DIR, ensure_runtime_dirs, load_config, state_file
DIR = APP_DIR
_cfg = load_config()
OUT = os.path.abspath(os.path.expanduser(_cfg.get("outdir") or os.path.join("~", "图片", "DslrDashboard")))
try:
    ensure_runtime_dirs(OUT)
except Exception:
    pass
LOG = state_file("auto_shoot.log")
STATE_PATH = state_file("auto_state.json")
PID_PATH = state_file("auto_shoot.pid")
STOP_FILE = state_file("auto_stop")
BEST_PATH = os.path.join(OUT, "auto_best.JPG")
INTERVAL = int(os.environ.get("AUTO_INTERVAL", "60"))
ONCE = "--once" in sys.argv

ISO_STEPS = [100, 125, 160, 200, 250, 320, 400, 500, 640, 800,
             1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6400]
EC_VALUES = [-2.0, -1.6, -1.3, -1.0, -0.6, -0.3, 0.0,
             0.3, 0.6, 1.0, 1.3, 1.6, 2.0]

# 初始参数：室内偏暗场景，先保证快门速度
state = {"iso": 1600, "ec": -0.6, "aperture": 4.0}
stop_flag = False
best = {"score": -1.0, "file": None}
shot_no = 0


def on_sig(sig, frm):
    global stop_flag
    stop_flag = True


signal.signal(signal.SIGTERM, on_sig)
signal.signal(signal.SIGINT, on_sig)


def log(msg):
    line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg
    print(line, flush=True)
    try:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except Exception:
        pass


def run(cmd, timeout=30, cwd=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "ignore")
    except subprocess.TimeoutExpired as e:
        return 124, (e.stdout or b"").decode("utf-8", "ignore") + "\nTIMEOUT"


def setcfg(key, val):
    rc, out = run(["gphoto2", "--set-config", f"{key}={val}"], timeout=25)
    if rc != 0:
        log(f"WARN set {key}={val} rc={rc}: {out.strip()[:120]}")
    return rc == 0


def apply_settings():
    setcfg("/main/capturesettings/autoexposuremode", "AV")
    setcfg("/main/capturesettings/aperture", str(int(state["aperture"])))
    setcfg("/main/capturesettings/focusmode", "One Shot")
    setcfg("/main/imgsettings/whitebalance", "Auto")
    setcfg("/main/capturesettings/meteringmode", "Evaluative")
    setcfg("/main/imgsettings/iso", str(state["iso"]))
    setcfg("/main/capturesettings/exposurecompensation", str(state["ec"]))


def stop_preview():
    run([os.path.join(DIR, "stop.sh")], timeout=15)
    waited = 0.0
    for _ in range(30):
        rc, _ = run(["pgrep", "-x", "lvstream"], timeout=5)
        rc2, _ = run(["pgrep", "-f", "^python3 " + os.path.join(DIR, "viewer.py") + "$"], timeout=5)
        if rc != 0 and rc2 != 0:
            time.sleep(0.8)
            break
        time.sleep(0.2)
        waited += 0.2
    if waited > 0.6:
        log(f"WARN stop_preview waited {waited:.1f}s for preview to exit")


def start_preview():
    subprocess.Popen([os.path.join(DIR, "start.sh")],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def newest_file(before):
    files = set(glob.glob(os.path.join(OUT, "IMG_*.JPG")))
    new = files - before
    if not new:
        return None
    return max(new, key=os.path.getmtime)


def capture():
    before = set(glob.glob(os.path.join(OUT, "IMG_*.JPG")))
    run(["gphoto2", "--set-config", "autofocusdrive=1"], timeout=20)
    time.sleep(0.8)
    rc, out = run(["gphoto2", "--capture-image-and-download", "--keep",
                   "--filename", "%f.JPG"], timeout=70, cwd=OUT)
    f = newest_file(before)
    if f is None:
        lines = [x.strip() for x in out.strip().splitlines() if x.strip()]
        detail = " | ".join(lines[:2] + lines[-1:]) if lines else "no output"
        psout = run(["ps", "-eo", "pid,cmd"], timeout=5)[1]
        holders = [x.strip() for x in psout.splitlines()
                   if any(k in x for k in ("viewer.py", "lvstream", "gphoto2"))
                   and "ps -eo" not in x and "loop.py" not in x]
        log(f"ERROR capture rc={rc}: {detail[:220]}")
        log("ERROR holders: " + (" ; ".join(holders[:6]) or "none"))
    return f


def exif_info(path):
    info = {}
    try:
        im = Image.open(path)
        ex = im.getexif()
        sub = {}
        try:
            sub = ex.get_ifd(ExifTags.IFD.Exif)
        except Exception:
            pass
        tags = {}
        for k, v in sub.items():
            tags[ExifTags.TAGS.get(k, k)] = v
        info["ExposureTime"] = tags.get("ExposureTime")
        info["FNumber"] = tags.get("FNumber")
        iso = tags.get("ISOSpeedRatings") or tags.get("ISOSpeed")
        if isinstance(iso, (tuple, list)):
            iso = iso[0]
        info["ISO"] = iso
        info["FocalLength"] = tags.get("FocalLength")
        info["ExposureBiasValue"] = tags.get("ExposureBiasValue")
    except Exception:
        pass
    return info


def parse_shutter(s):
    try:
        if isinstance(s, (int, float)):
            return float(s)
        s = str(s)
        if "/" in s:
            a, b = s.split("/")
            return float(a) / float(b)
        return float(s)
    except Exception:
        return None


def evaluate(path):
    """Subject-aware-ish quality check, resolution-normalized to 1200px width."""
    im = Image.open(path).convert("L")
    w, h = im.size
    if w > 1200:
        im = im.resize((1200, max(1, int(h * 1200.0 / w))), Image.BILINEAR)
    g = np.asarray(im, dtype=np.float32)
    if g.shape[0] < 3 or g.shape[1] < 3:
        return None
    lap = float(np.var(4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1]
                       - g[1:-1, :-2] - g[1:-1, 2:]))
    p90, p95, p99 = [float(x) for x in np.percentile(g, [90, 95, 99])]
    hi_mean = float(g[g >= p90].mean()) if (g >= p90).any() else 0.0
    clip = float((g > 250).mean() * 100.0)
    return {"mean": float(g.mean()), "p95": p95, "p99": p99,
            "hi_mean": hi_mean, "clip": clip, "sharp": lap}


def score_of(m, exif):
    s = 0.0
    # 清晰度占 50 分（sharp 30+ 即接近满分；模糊时迅速下降）
    s += min(50.0, max(0.0, m["sharp"]) / 35.0 * 50.0)
    # 曝光占 30 分：高光均值 140~190 且几乎不溢出
    if m["clip"] <= 1.0 and 140 <= m["hi_mean"] <= 195:
        s += 30.0
    elif m["clip"] <= 2.0 and 120 <= m["hi_mean"] <= 210:
        s += 18.0
    elif m["clip"] > 4.0 or m["hi_mean"] < 80:
        s += 0.0
    else:
        s += 8.0
    # 快门速度占 15 分
    sh = parse_shutter(exif.get("ExposureTime"))
    if sh is not None:
        if sh <= 1 / 125.0:
            s += 15.0
        elif sh <= 1 / 60.0:
            s += 11.0
        elif sh <= 1 / 30.0:
            s += 6.0
        elif sh <= 1 / 10.0:
            s += 2.0
    else:
        s += 6.0
    # ISO 噪声惩罚
    iso = exif.get("ISO") or state["iso"]
    try:
        iso = float(iso)
        if iso <= 800:
            s += 5.0
        elif iso <= 1600:
            s += 3.0
        elif iso >= 6400:
            s -= 3.0
    except Exception:
        pass
    return max(0.0, min(100.0, s))


def nearest_ec(v):
    return min(EC_VALUES, key=lambda x: abs(x - v))


def tune(m, exif):
    """根据评估结果调整 EC 和 ISO。"""
    changed = []
    # --- 曝光补偿：按高光/溢出调 ---
    ec = state["ec"]
    new_ec = ec
    if m["clip"] > 1.2 or m["hi_mean"] > 198:
        new_ec = nearest_ec(ec - 0.3)
    elif m["hi_mean"] < 128 and m["clip"] < 0.2:
        new_ec = nearest_ec(ec + 0.3)
    if abs(new_ec - ec) > 1e-6:
        state["ec"] = new_ec
        setcfg("/main/capturesettings/exposurecompensation", str(new_ec))
        changed.append(f"EC {ec:+.1f}->{new_ec:+.1f}")

    # --- ISO / 快门 ---
    sh = parse_shutter(exif.get("ExposureTime"))
    iso = state["iso"]
    if iso not in ISO_STEPS:
        iso = min(ISO_STEPS, key=lambda x: abs(x - iso))
    idx = ISO_STEPS.index(iso)
    sharp_ok = m["sharp"] >= 12.0
    new_iso = iso
    if sh is not None:
        if sh > 1 / 40.0 and iso < 6400:
            # 计算达到目标快门所需的 ISO；清晰度不足时目标更快
            target_sh = (1 / 50.0) if sharp_ok else (1 / 90.0)
            desired = iso * (sh / target_sh)
            cap = 3200 if sharp_ok else 6400
            desired = min(cap, desired)
            cand = [x for x in ISO_STEPS if x >= desired]
            if cand:
                new_iso = min(cand[0], cap)
        elif sharp_ok and sh > 1 / 160.0 and iso > 800:
            # 快门有富余时逐档降低 ISO 降噪，但不让快门慢于约 1/50
            cand = None
            for j in range(idx - 1, -1, -1):
                trial = ISO_STEPS[j]
                if trial < 800:
                    break
                if sh * (trial / float(iso)) <= 1 / 50.0:
                    cand = trial
                else:
                    break
            if cand is not None:
                new_iso = cand
    if new_iso != iso:
        state["iso"] = new_iso
        setcfg("/main/imgsettings/iso", str(new_iso))
        changed.append(f"ISO {iso}->{new_iso}")
    return changed


def save_state():
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({"state": state, "best": best, "updated": time.strftime("%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def fmt_shutter(sh):
    if sh is None:
        return "?"
    if sh >= 1:
        return f"{sh:.1f}s"
    return f"1/{int(round(1.0 / sh))}"


def process_shot(path):
    global shot_no
    m = evaluate(path)
    if m is None:
        log(f"WARN evaluate failed {os.path.basename(path)}")
        return None, []
    ex = exif_info(path)
    shot_no += 1
    sc = score_of(m, ex)
    sh = parse_shutter(ex.get("ExposureTime"))
    log(f"shot #{shot_no} {os.path.basename(path)} "
        f"exp={fmt_shutter(sh)} f/{ex.get('FNumber') or state['aperture']} "
        f"ISO={ex.get('ISO') or state['iso']} EC={ex.get('ExposureBiasValue')} "
        f"hi={m['hi_mean']:.0f} clip={m['clip']:.2f}% sharp={m['sharp']:.1f} score={sc:.0f}")
    if sc > best["score"]:
        best["score"] = sc
        best["file"] = path
        try:
            os.makedirs(OUT, exist_ok=True)
            shutil.copy2(path, BEST_PATH)
            log(f"NEW BEST {os.path.basename(path)} score={sc:.0f} -> {os.path.basename(BEST_PATH)}")
        except Exception as e:
            log(f"WARN copy best failed: {e}")
    ch = tune(m, ex)
    if ch:
        log("auto-tune: " + ", ".join(ch))
    save_state()
    return {"m": m, "ex": ex, "score": sc, "sharp": m["sharp"]}, ch


def good_enough(res):
    if not res:
        return False
    m = res["m"]
    return m["sharp"] >= 12.0 and m["clip"] <= 2.0 and 115 <= m["hi_mean"] <= 210


def main():
    global stop_flag
    try:
        with open(PID_PATH, "w") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    try:
        os.remove(STOP_FILE)
    except Exception:
        pass
    log(f"loop start: interval={INTERVAL}s aperture=f/{state['aperture']} "
        f"ISO={state['iso']} EC={state['ec']}")
    stop_preview()
    apply_settings()
    try:
        while not stop_flag:
            t_next = time.time() + INTERVAL
            stop_preview()
            path = capture()
            res = None
            retries = 0
            while path:
                res, _ = process_shot(path)
                if stop_flag or good_enough(res):
                    break
                if retries >= 2:
                    log("not perfect after retries, keep going")
                    break
                retries += 1
                reason = []
                if res:
                    if res["sharp"] < 12.0:
                        reason.append(f"blur(sharp={res['sharp']:.1f})")
                    if res["m"]["clip"] > 2.0:
                        reason.append(f"clip={res['m']['clip']:.1f}%")
                    elif res["m"]["hi_mean"] < 115:
                        reason.append(f"dark(hi={res['m']['hi_mean']:.0f})")
                    elif res["m"]["hi_mean"] > 210:
                        reason.append(f"bright(hi={res['m']['hi_mean']:.0f})")
                log(f"retry #{retries}: {', '.join(reason) or 'quality'}")
                path = capture()
            if path is None:
                log("shot failed, waiting next cycle")
            if ONCE:
                break
            if not stop_flag:
                start_preview()
            # 每 INTERVAL 秒一张（从本次循环开始计）
            while not stop_flag and time.time() < t_next:
                if os.path.exists(STOP_FILE):
                    stop_flag = True
                    break
                time.sleep(min(1.0, max(0.05, t_next - time.time())))
    finally:
        try:
            os.remove(PID_PATH)
        except Exception:
            pass
        try:
            os.remove(STOP_FILE)
        except Exception:
            pass
        log("loop stopped")
        start_preview()


if __name__ == "__main__":
    main()
