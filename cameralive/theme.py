# -*- coding: utf-8 -*-
"""界面主题：统一配色、字体层级与状态反馈颜色。"""
import os

PALETTE = {
    "bg_app": "#111317",
    "bg_panel": "#1f2329",
    "bg_dark": "#16191e",
    "bg_card": "#262b33",
    "bg_input": "#2c323b",
    "bg_hover": "#3a424e",
    "text": "#f1f3f5",
    "text_muted": "#aab2bf",
    "text_dim": "#8b93a1",
    "accent": "#3b82f6",
    "accent_hover": "#5b9bff",
    "gold": "#d6b25e",
    "gold_hover": "#e8c676",
    "gold_text": "#1a1a1a",
    "success": "#69db7c",
    "warning": "#ffd43b",
    "danger": "#ff6b6b",
    "info": "#74c0fc",
}

_NOTO = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_FAMILY = os.environ.get(
    "CAMERA_LIVE_FONT",
    "Noto Sans CJK SC" if os.path.exists(_NOTO) else "DejaVu Sans",
)
FONT_MONO = "DejaVu Sans Mono"


def ui_font(size=10, bold=False):
    return (FONT_FAMILY, int(size), "bold") if bold else (FONT_FAMILY, int(size))


def status_level(text):
    t = str(text or "")
    if any(k in t for k in ("失败", "错误", "未连接", "已断开", "无法", "超时", "占用", "请先")):
        return "error"
    if any(k in t for k in ("完成", "成功", "已保存", "已应用", "已设置", "已启动", "就绪", "已停止")):
        return "success"
    if any(k in t for k in ("正在", "请稍候", "等待", "同步中", "拍摄中", "分析")):
        return "busy"
    return "info"


def status_color(level):
    return {
        "error": PALETTE["danger"],
        "success": PALETTE["success"],
        "busy": PALETTE["warning"],
        "info": PALETTE["info"],
    }.get(level, PALETTE["info"])


def apply_dark_option_menu(menu, accent=None):
    accent = accent or PALETTE["accent"]
    menu.configure(width=10, bg=PALETTE["bg_input"], fg=PALETTE["text"],
                   activebackground=PALETTE["bg_hover"], activeforeground=PALETTE["text"],
                   highlightthickness=0, relief="flat", bd=0,
                   font=ui_font(10))
    menu["menu"].configure(bg=PALETTE["bg_input"], fg=PALETTE["text"],
                           activebackground=accent, activeforeground="white",
                           font=ui_font(10))
    return menu


def style_secondary_button(btn):
    btn.configure(bg=PALETTE["bg_input"], fg=PALETTE["text"],
                  activebackground=PALETTE["bg_hover"], activeforeground=PALETTE["text"],
                  relief="flat", bd=0, highlightthickness=0,
                  font=ui_font(10), cursor="hand2")
    return btn
