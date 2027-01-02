# -*- coding: utf-8 -*-
import os
import unittest

import master
import viewer
from cameralive import app as app_module
from cameralive import master as master_pkg


class EntrypointTests(unittest.TestCase):
    def test_viewer_entry_exports_app(self):
        self.assertTrue(hasattr(viewer, "App"))
        for name in ("on_capture", "on_master_capture", "on_master_apply",
                     "on_master_critique", "tick", "on_close"):
            self.assertTrue(callable(getattr(viewer.App, name, None)), name)

    def test_master_package_api_and_shim(self):
        for name in ("analyze", "recommend", "critique", "grade_image",
                     "grade_file", "ask_llm", "fmt_settings", "read_exif"):
            self.assertTrue(callable(getattr(master_pkg, name, None)), name)
            self.assertEqual(getattr(master, name), getattr(master_pkg, name))

    def test_project_has_no_hardcoded_home_user_in_runtime_code(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        checked = ["viewer.py", "master.py", "loop.py"]
        for d in ("cameralive", os.path.join("cameralive", "master")):
            for fn in os.listdir(os.path.join(root, d)):
                if fn.endswith(".py"):
                    checked.append(os.path.join(d, fn))
        for rel in checked:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn("/home/hfm", src, rel)

    def test_preview_and_ai_interval_settings_are_bounded(self):
        self.assertGreaterEqual(app_module.PREVIEW_FPS, 5)
        self.assertLessEqual(app_module.PREVIEW_FPS, 30)
        self.assertLessEqual(app_module.AI_MIN_INTERVAL, app_module.AI_MAX_INTERVAL)


if __name__ == "__main__":
    unittest.main()
