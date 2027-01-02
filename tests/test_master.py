# -*- coding: utf-8 -*-
import os
import tempfile
import unittest

from PIL import Image, ImageDraw

from cameralive import master


def make_sample(path, size=(640, 480)):
    im = Image.new("RGB", size, (70, 95, 125))
    d = ImageDraw.Draw(im)
    for y in range(size[1]):
        c = int(35 + 160 * y / max(1, size[1] - 1))
        d.line([(0, y), (size[0], y)], fill=(c, int(c * 0.9), int(c * 0.8)))
    d.rectangle([size[0] * 0.35, size[1] * 0.25, size[0] * 0.65, size[1] * 0.75],
                fill=(190, 155, 125))
    im.save(path, quality=92)
    return path


class MasterCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.sample = make_sample(os.path.join(cls.tmp.name, "sample.JPG"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_analyze_fast_and_full(self):
        for fast in (True, False):
            res = master.analyze(self.sample, fast=fast)
            self.assertNotIn("error", res)
            self.assertIn(res["scene"], master.SCENES)
            self.assertEqual(len(res["scores"]), 5)
            self.assertGreaterEqual(res["total"], 0)
            self.assertLessEqual(res["total"], 100)
            self.assertIn("metrics", res)
            self.assertIn("hints", res)

    def test_recommend_all_scenes(self):
        ana = master.analyze(self.sample, fast=True)
        for scene in master.SCENES:
            if scene == "auto":
                continue
            rec = master.recommend(scene, ana["metrics"], {}, {})
            self.assertEqual(rec["scene"], scene)
            self.assertTrue(rec["settings"])
            self.assertIn("/main/capturesettings/autoexposuremode", rec["settings"])
            self.assertTrue(rec["notes"])

    def test_fit_choice_respects_camera_choices(self):
        camcfg = {
            "/main/imgsettings/iso": {"choices": ["0 100", "1 200", "2 400", "3 800"]},
            "/main/capturesettings/aperture": {"choices": ["0 4", "1 5.6", "2 8"]},
        }
        self.assertEqual(master._fit_choice("/main/imgsettings/iso", "410", camcfg), "400")
        self.assertEqual(master._fit_choice("/main/capturesettings/aperture", "7", camcfg), "8")
        self.assertEqual(master._nearest_ec(0.35), 0.3)
        self.assertIn("模式", master.fmt_settings({" /main/capturesettings/autoexposuremode".strip(): "AV"}))

    def test_critique_and_report(self):
        res = master.critique(self.sample)
        self.assertIn("critique", res)
        self.assertIn("综合评分", res["critique"])
        rp = os.path.join(self.tmp.name, "report.txt")
        master.save_report(res, rp)
        self.assertTrue(os.path.exists(rp))
        with open(rp, encoding="utf-8") as f:
            self.assertIn("综合评分", f.read())

    def test_grade_profiles(self):
        for profile in ("standard", "portrait", "landscape", "mono", "none"):
            out = master.grade_image(self.sample, profile)
            self.assertEqual(out.size, (640, 480))
            self.assertEqual(out.mode, "RGB")
        dst = os.path.join(self.tmp.name, "graded.jpg")
        out_path = master.grade_file(self.sample, "standard", dst=dst)
        self.assertEqual(out_path, dst)
        self.assertTrue(os.path.exists(dst))


if __name__ == "__main__":
    unittest.main()
