# -*- coding: utf-8 -*-
"""无相机 UI 冒烟测试：验证窗口构建、标签切换、高级设置与动态帧率。

没有图形显示时会自动跳过；CI 可用 xvfb-run 运行。
"""
import os
import tempfile
import time
import unittest
from unittest import mock


def _can_tk():
    try:
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        r.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(_can_tk(), "需要图形显示（可用 xvfb-run）")
class GuiSmokeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_switch_tabs_advanced_dialog_and_pacing(self):
        from cameralive import app as app_module
        from cameralive import paths
        cfg = dict(paths.DEFAULT_CFG)
        cfg["outdir"] = self.tmp.name
        with mock.patch.object(app_module, "load_config", lambda: dict(cfg)), \
             mock.patch.object(app_module, "save_config", lambda c: None), \
             mock.patch.object(app_module.Stream, "start", lambda self: None), \
             mock.patch.object(app_module.Stream, "stop", lambda self: None), \
             mock.patch.object(app_module.App, "_startup", lambda self: None):
            app = app_module.App()
            try:
                app.root.update_idletasks()
                self.assertTrue(app.capture_btn.winfo_exists())
                self.assertTrue(app.tab_cam_btn.winfo_exists())
                self.assertTrue(app.tab_master_btn.winfo_exists())
                self.assertTrue(app.tab_settings_btn.winfo_exists())
                self.assertTrue(app.master_scene_lbl.winfo_exists())
                app.switch_tab("master")
                app.root.update_idletasks()
                self.assertTrue(app.master_page.winfo_ismapped())
                app.switch_tab("cam")
                app.root.update_idletasks()
                self.assertTrue(app.cam_page.winfo_ismapped())
                # 动态帧率：活动时高于静置时
                app.pacing.configure(active_fps=20, idle_fps=6)
                app.pacing.mark_activity(100.0)
                self.assertAlmostEqual(app.pacing.interval(101.0), 1 / 20.0, places=3)
                self.assertAlmostEqual(app.pacing.interval(200.0), 1 / 6.0, places=3)
                self.assertAlmostEqual(app.pacing.interval(200.0, busy=True), 1 / 20.0, places=3)
                # 高级设置窗口可创建并销毁
                app.open_advanced_dialog()
                app.root.update()
                tops = [w for w in app.root.winfo_children() if w.winfo_class() == "Toplevel"]
                self.assertTrue(tops)
                tops[-1].destroy()
                app.root.update()
            finally:
                app.on_close()


if __name__ == "__main__":
    unittest.main()
