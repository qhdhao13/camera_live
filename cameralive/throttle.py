# -*- coding: utf-8 -*-
"""自适应节流器：让实时分析在保证响应的同时降低 CPU 占用。"""


class AdaptiveThrottle:
    """根据上一次处理耗时动态调整分析间隔。

    - 处理很快：逐步缩短间隔，保持实时感
    - 处理较慢：拉长间隔，避免后台线程持续占满 CPU
    """

    def __init__(self, min_interval=0.9, max_interval=3.0, target=0.35):
        self.min_interval = float(min_interval)
        self.max_interval = float(max_interval)
        self.target = float(target)
        self.interval = float(min_interval)
        self.last_start = -1e9
        self.last_duration = 0.0
        self.runs = 0

    def reset(self):
        self.interval = self.min_interval
        self.last_start = -1e9
        self.last_duration = 0.0
        self.runs = 0

    def ready(self, now, busy=False, enabled=True, urgent=False):
        if not enabled or busy:
            return False
        gap = min(self.interval, 0.45) if urgent else self.interval
        return (now - self.last_start) >= gap

    def begin(self, now):
        self.last_start = float(now)
        self.runs += 1

    def finish(self, duration):
        self.last_duration = max(0.0, float(duration))
        if self.last_duration > self.target * 1.6:
            self.interval = min(self.max_interval, self.interval * 1.35 + 0.1)
        elif self.last_duration < self.target * 0.7:
            self.interval = max(self.min_interval, self.interval * 0.85)
        return self.interval


class FrameRateController:
    """动态预览帧率：操作/拍摄时高帧率，静置取景时自动降帧省 CPU。"""

    def __init__(self, active_fps=20, idle_fps=7, boost_seconds=3.0):
        self.active_fps = max(5.0, min(30.0, float(active_fps)))
        self.idle_fps = max(3.0, min(30.0, float(idle_fps)))
        self.boost_seconds = max(0.5, float(boost_seconds))
        self.last_activity = -1e9
        self.mode = "idle"

    def configure(self, active_fps=None, idle_fps=None, boost_seconds=None):
        if active_fps is not None:
            self.active_fps = max(5.0, min(30.0, float(active_fps)))
        if idle_fps is not None:
            self.idle_fps = max(3.0, min(30.0, float(idle_fps)))
        if boost_seconds is not None:
            self.boost_seconds = max(0.5, float(boost_seconds))
        if self.idle_fps > self.active_fps:
            self.idle_fps = self.active_fps

    def mark_activity(self, now=None):
        self.last_activity = float(now if now is not None else 0.0)

    def interval(self, now, busy=False):
        active = bool(busy) or (now - self.last_activity) <= self.boost_seconds
        self.mode = "active" if active else "idle"
        fps = self.active_fps if active else self.idle_fps
        return 1.0 / max(1.0, fps)
