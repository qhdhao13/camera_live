# -*- coding: utf-8 -*-
"""摄影大师智能体（模块化版）。

保留原有公开接口：analyze / recommend / critique / grade_image / grade_file /
ask_llm 以及供界面调用的工具函数。各子模块职责：
  knowledge.py  场景、大师心法、参数步进
  utils.py      参数适配与格式化
  analysis.py   画面分析、场景识别、评分与建议
  advisor.py    参数推荐、闭环调参与达标判断
  critique.py   成片点评、报告与 LLM
  grade.py      场景调色
  cli.py        命令行入口
"""
from .knowledge import (
    APERTURE_STEPS, EC_STEPS, ISO_STEPS, MASTERS, SCENE_LESSON,
    SCENE_MASTER, SCENE_NAMES, SCENE_UI, SCENES, SETTING_ORDER,
    SHUTTER_FAST,
)
from .utils import (
    _clamp, _fit_choice, _fmt_shutter, _load_pil, _nearest_ec, _nearest_iso,
    _next_iso, _parse_choices, _parse_shutter, _resize_rgb, fmt_settings,
)
from .analysis import (
    _detect_eyes, _detect_horizon, _get_saliency, _lap_var, _load_cascades,
    _saliency_subject, analyze, build_hints, classify_scene, detect_face,
    grade_of, score_metrics,
)
from .advisor import good_enough, recommend, tune_after_shot
from .critique import _llm_prompt, ask_llm, critique, read_exif, save_report
from .grade import GRADE_PROFILES, grade_file, grade_image
