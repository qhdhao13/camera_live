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

    def ready(self, now, busy=False, enabled=True):
        if not enabled or busy:
            return False
        return (now - self.last_start) >= self.interval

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
