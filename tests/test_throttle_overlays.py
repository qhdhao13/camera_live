# -*- coding: utf-8 -*-
import unittest

from PIL import Image

from cameralive.overlays import (
    OverlayCache, build_master_overlay_layer, draw_guide, draw_histogram,
)
from cameralive.theme import status_level
from cameralive.throttle import AdaptiveThrottle


class ThrottleAndOverlayTests(unittest.TestCase):
    def test_adaptive_throttle(self):
        t = AdaptiveThrottle(min_interval=1.0, max_interval=3.0, target=0.3)
        self.assertTrue(t.ready(0.0))
        t.begin(0.0)
        self.assertFalse(t.ready(0.5))
        self.assertTrue(t.ready(1.0))
        slow_interval = t.finish(2.0)
        self.assertGreater(slow_interval, 1.0)
        fast_interval = t.finish(0.05)
        self.assertLessEqual(fast_interval, slow_interval)
        t.reset()
        self.assertEqual(t.interval, 1.0)
        self.assertFalse(t.ready(10.0, busy=True))
        self.assertFalse(t.ready(10.0, enabled=False))

    def test_overlay_layers_and_cache(self):
        size = (400, 300)
        base = Image.new("RGB", size, (50, 60, 70))
        res = {"scene_name": "风光", "total": 88.0, "grade": "A",
               "metrics": {"face_box": [0.3, 0.2, 0.2, 0.3], "horizon_found": True, "tilt": 1.2},
               "hints": [{"level": "tip", "text": "水平线保持端正"}]}
        layer = build_master_overlay_layer(size, res)
        self.assertEqual(layer.size, size)
        grid_layer = build_master_overlay_layer(size, {}, grid_only=True)
        self.assertEqual(grid_layer.size, size)
        cache = OverlayCache()
        calls = {"n": 0}

        def build(s):
            calls["n"] += 1
            return build_master_overlay_layer(s, res)
        out1 = cache.composite(base, ("k1", size), build)
        out2 = cache.composite(base, ("k1", size), build)
        self.assertEqual(calls["n"], 1)
        self.assertEqual(out1.size, size)
        self.assertEqual(out2.size, size)
        cache.composite(base, ("k2", size), build)
        self.assertEqual(calls["n"], 2)
        self.assertNotEqual(base.tobytes(), out1.tobytes())

    def test_guide_histogram_and_status(self):
        im = Image.new("RGB", (640, 480), (100, 110, 120))
        self.assertEqual(draw_guide(im, None).size, im.size)
        guided = draw_guide(im, (0.25, 0.1, 0.75, 0.9))
        self.assertNotEqual(im.tobytes(), guided.tobytes())
        self.assertEqual(draw_histogram(im).size, im.size)
        self.assertEqual(status_level("大师拍摄完成"), "success")
        self.assertEqual(status_level("拍摄失败"), "error")
        self.assertEqual(status_level("正在分析…"), "busy")
        self.assertEqual(status_level("实时取景已启动"), "success")


if __name__ == "__main__":
    unittest.main()
