# -*- coding: utf-8 -*-
"""参数推荐、成片闭环调参与达标判断。"""
from .analysis import classify_scene
from .knowledge import (
    APERTURE_STEPS, EC_STEPS, ISO_STEPS, MASTERS, SCENE_LESSON, SCENE_MASTER,
    SCENE_NAMES, SCENES,
    SETTING_ORDER, SHUTTER_FAST,
)
from .utils import (
    _clamp, _fit_choice, _fmt_shutter, _nearest_ec, _nearest_iso, _next_iso,
    fmt_settings,
    _parse_choices, _parse_shutter,
)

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
