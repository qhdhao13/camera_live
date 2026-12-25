#!/usr/bin/env python3
"""Every INTERVAL seconds: stop live preview, autofocus, shoot, evaluate, tune, restart preview."""
import os, sys, time, json, subprocess, glob, signal
from PIL import Image
import numpy as np

DIR = os.path.dirname(os.path.abspath(__file__))
OUT = "/home/hfm/图片/DslrDashboard"
LOG = os.path.join(DIR, "loop.log")
INTERVAL = 60
EC_STEP = 0.3
ISO_STEPS = [100,125,160,200,250,320,400,500,640,800,1000,1250,1600,2000,2500,3200]
EC_VALUES = [-0.3, 0.0, 0.3, 0.6, 1.0, 1.3]

state = {"iso": 1600, "ec": 0.3, "aperture": 4.0}
stop_flag = False

def on_sig(sig, frm):
    global stop_flag
    stop_flag = True
signal.signal(signal.SIGTERM, on_sig)
signal.signal(signal.SIGINT, on_sig)

def log(msg):
    line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")

def run(cmd, timeout=30, cwd=None):
    try:
        p = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=cwd,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "ignore")
    except subprocess.TimeoutExpired as e:
        return 124, (e.stdout or b"").decode("utf-8", "ignore") + "\nTIMEOUT"

def setcfg(key, val):
    rc, out = run(["gphoto2", f"--set-config", f"{key}={val}"], timeout=25)
    if rc != 0:
        log(f"WARN set {key}={val} rc={rc}: {out.strip()[:120]}")
    return rc == 0

def apply_settings():
    setcfg("/main/capturesettings/autoexposuremode", "AV")
    setcfg("/main/capturesettings/aperture", "4")
    setcfg("/main/imgsettings/iso", str(state["iso"]))
    setcfg("/main/imgsettings/whitebalance", "Auto")
    setcfg("/main/capturesettings/focusmode", "One Shot")
    setcfg("/main/capturesettings/exposurecompensation", str(state["ec"]))

def stop_preview():
    run([os.path.join(DIR, "stop.sh")], timeout=15)
    for _ in range(20):
        rc, _ = run(["pgrep", "-x", "lvstream"], timeout=5)
        if rc != 0:
            break
        time.sleep(0.2)

def start_preview():
    # start in background; start.sh itself sleeps a few seconds for readiness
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
    run(["gphoto2", "--set-config", "autofocusdrive=1"], timeout=30)
    time.sleep(0.9)
    rc, out = run(["gphoto2", "--capture-image-and-download", "--keep",
                   "--filename", "%f.JPG"], timeout=90, cwd=OUT)
    f = newest_file(before)
    if f is None:
        # maybe gphoto2 created capture_preview or failed; check output
        log(f"ERROR capture rc={rc}: {out.strip()[:200]}")
    return f

def exif_info(path):
    rc, out = run(["exiftool", "-j", "-ExposureTime", "-FNumber", "-ISO",
                   "-FocalLength", "-ExposureCompensation", path], timeout=15)
    try:
        d = json.loads(out)[0]
    except Exception:
        d = {}
    return d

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
    im = Image.open(path).convert("L")
    g = np.asarray(im, dtype=np.float32)
    mean = float(g.mean()); p50 = float(np.median(g))
    p95 = float(np.percentile(g, 95)); clip = float((g > 250).mean())
    face = np.asarray(im.crop((2000, 300, 3600, 1800)), dtype=np.float32)
    def lap(a):
        return float(np.var(4*a[1:-1,1:-1] - a[:-2,1:-1] - a[2:,1:-1] - a[1:-1,:-2] - a[1:-1,2:]))
    return {"mean": mean, "p50": p50, "p95": p95, "clip": clip,
            "lap_full": lap(g), "lap_face": lap(face)}

def tune(metrics, exif):
    """Adjust EC for brightness and ISO to keep shutter >= ~1/60, reducing noise when possible."""
    changed = []
    mean = metrics["mean"]; clip = metrics["clip"]
    # Brightness: target mean 105..132
    ec = state["ec"]
    if mean < 98:
        # brighten by +0.3
        idx = min(range(len(EC_VALUES)), key=lambda i: abs(EC_VALUES[i] - (ec + EC_STEP)))
        if EC_VALUES[idx] != ec:
            ec = EC_VALUES[idx]
    elif mean > 135 or clip > 0.02:
        idx = min(range(len(EC_VALUES)), key=lambda i: abs(EC_VALUES[i] - (ec - EC_STEP)))
        if EC_VALUES[idx] != ec:
            ec = EC_VALUES[idx]
    if ec != state["ec"]:
        state["ec"] = ec; setcfg("/main/capturesettings/exposurecompensation", str(ec))
        changed.append(f"EC->{ec}")
    # Shutter guard: too slow -> raise ISO; fast & noisy -> lower ISO
    sh = parse_shutter(exif.get("ExposureTime"))
    iso = state["iso"]; i = ISO_STEPS.index(iso) if iso in ISO_STEPS else ISO_STEPS.index(1600)
    new_i = i
    if sh is not None and sh > 1/55 and i < len(ISO_STEPS)-1:
        new_i = i + 1
    elif sh is not None and sh <= 1/160 and i > ISO_STEPS.index(800):
        new_i = i - 1
    if new_i != i:
        state["iso"] = ISO_STEPS[new_i]
        setcfg("/main/imgsettings/iso", str(state["iso"]))
        changed.append(f"ISO->{state['iso']}")
    return changed

def main():
    shots = 0
    log(f"loop start: aperture=f/4, ISO={state['iso']}, EC=+{state['ec']}, interval={INTERVAL}s")
    apply_settings()
    t_next = time.time()
    while not stop_flag:
        t0 = time.time()
        stop_preview()
        path = capture()
        retry = 0
        while path and retry < 2:
            m = evaluate(path)
            if m["lap_face"] >= 7.0:
                break
            log(f"sharpness low ({m['lap_face']:.1f}) -> refocus retry {retry+1}")
            path2 = capture()
            if path2:
                path = path2
            retry += 1
        if path:
            m = evaluate(path)
            ex = exif_info(path)
            shots += 1
            log(f"shot #{shots} {os.path.basename(path)} exp={ex.get('ExposureTime')} f/{ex.get('FNumber')} "
                f"ISO={ex.get('ISO')} EC={ex.get('ExposureCompensation')} "
                f"mean={m['mean']:.1f} p95={m['p95']:.0f} clip={m['clip']*100:.2f}% "
                f"lap_face={m['lap_face']:.1f}")
            ch = tune(m, ex)
            if ch:
                log("auto-tune: " + ", ".join(ch))
        else:
            log("shot failed")
        if not stop_flag:
            start_preview()
        # schedule next at t_next + INTERVAL
        t_next = max(t_next + INTERVAL, time.time() + 3)
        while not stop_flag and time.time() < t_next:
            time.sleep(min(1.0, t_next - time.time()))
    log("loop stopped")

if __name__ == "__main__":
    main()
