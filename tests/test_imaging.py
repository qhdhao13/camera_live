# -*- coding: utf-8 -*-
import os
import tempfile
import unittest

from PIL import Image, ImageDraw

from cameralive import imaging


class ImagingTests(unittest.TestCase):
    def test_analyze_quality_crop_and_sheet(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "IMG_0001.JPG")
            im = Image.new("RGB", (800, 600), (120, 120, 120))
            dr = ImageDraw.Draw(im)
            dr.rectangle([300, 150, 500, 400], fill=(190, 160, 140))
            dr.line([(0, 300), (800, 300)], fill=(30, 30, 30), width=4)
            im.save(p, quality=92)
            m = imaging.analyze_photo(p)
            self.assertGreater(m["mean"], 0)
            self.assertIn("曝光", imaging.quality_text(p))
            box = imaging.id_crop_box((800, 600), (300, 150, 200, 250), (295, 413))
            self.assertEqual(len(box), 4)
            self.assertLess(box[0], box[2])
            self.assertLess(box[1], box[3])
            sheet, copies = imaging.make_print_sheet(im.resize((295, 413)), (295, 413),
                                                      "20260101_120000", d)
            self.assertTrue(os.path.exists(sheet))
            self.assertGreater(copies, 0)
            self.assertEqual(imaging.detect_face(Image.new("RGB", (200, 200), (0, 0, 0))), None)


if __name__ == "__main__":
    unittest.main()
