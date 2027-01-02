#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""兼容入口：摄影大师智能体已拆分到 cameralive/master/。

用法保持兼容：python3 master.py 图片1 [图片2 ...] [--grade]
"""
from cameralive.master import (  # noqa: F401
    APERTURE_STEPS, EC_STEPS, GRADE_PROFILES, ISO_STEPS, MASTERS,
    SCENE_LESSON, SCENE_MASTER, SCENE_NAMES, SCENE_UI, SCENES, SETTING_ORDER,
    SHUTTER_FAST, _clamp, _detect_eyes, _fit_choice, _fmt_shutter, _llm_prompt,
    _load_pil, _nearest_ec, _nearest_iso, _next_iso, _parse_choices,
    _parse_shutter, _resize_rgb, analyze, ask_llm, build_hints, classify_scene,
    critique, detect_face, fmt_settings, good_enough, grade_file, grade_image,
    grade_of, read_exif, recommend, save_report, score_metrics, tune_after_shot,
)
from cameralive.master.cli import _cli


if __name__ == "__main__":
    _cli()
