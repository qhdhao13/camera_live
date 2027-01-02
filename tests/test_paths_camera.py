# -*- coding: utf-8 -*-
import json
import os
import tempfile
import unittest

from cameralive import paths
from cameralive.camera import parse_camera_config_output, parse_card_files, photo_key


class PathsAndCameraTests(unittest.TestCase):
    def test_paths_respect_environment(self):
        env = {"CAMERA_LIVE_HOME": "/tmp/cl-home",
               "CAMERA_LIVE_OUTDIR": "/tmp/cl-out",
               "CAMERA_LIVE_CONFIG": "/tmp/cl-cfg.json",
               "CAMERA_LIVE_MODELS": "/tmp/cl-models",
               "CAMERA_LIVE_STATE_DIR": "/tmp/cl-state"}
        self.assertEqual(paths.default_outdir(env), "/tmp/cl-out")
        self.assertEqual(paths.config_path(env), "/tmp/cl-cfg.json")
        self.assertEqual(paths.models_dir(env), "/tmp/cl-models")
        self.assertEqual(paths._state_dir(env), "/tmp/cl-state")

    def test_default_outdir_uses_home_not_hardcoded_user(self):
        env = {"HOME": "/tmp/some-user"}
        out = paths.default_outdir(env)
        self.assertTrue(out.startswith("/tmp/some-user"))
        self.assertNotIn("/home/hfm", out)

    def test_config_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            cfg_path = os.path.join(d, "config.json")
            cfg = dict(paths.DEFAULT_CFG)
            cfg["iso"] = "1600"
            cfg["outdir"] = os.path.join(d, "photos")
            paths.save_config(cfg, cfg_path)
            loaded = paths.load_config(cfg_path)
            self.assertEqual(loaded["iso"], "1600")
            self.assertEqual(loaded["outdir"], cfg["outdir"])
            with open(cfg_path, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["iso"], "1600")

    def test_parse_camera_config_output(self):
        out = """/main/imgsettings/iso
Label: ISO Speed
Current: 800
Choice: 0 100
Choice: 1 800
END
/main/capturesettings/aperture
Current: 4
Choice: 0 4
END
"""
        cfg = parse_camera_config_output(out)
        self.assertEqual(cfg["/main/imgsettings/iso"]["current"], "800")
        self.assertEqual(len(cfg["/main/imgsettings/iso"]["choices"]), 2)
        self.assertEqual(cfg["/main/capturesettings/aperture"]["current"], "4")

    def test_parse_card_files_and_photo_key(self):
        out = """There are files in folder '/store_00010001/DCIM'.
#1 IMG_0001.JPG
#2 IMG_0002.CR2
"""
        rows = parse_card_files(out)
        self.assertEqual(rows[0], ("IMG_0001.JPG", "/store_00010001/DCIM/IMG_0001.JPG"))
        self.assertEqual(photo_key("/x/IMG_0100.JPG")[1], 100)
        self.assertEqual(photo_key("/x/master_report_20260101_120000.txt")[0], 1)


if __name__ == "__main__":
    unittest.main()
