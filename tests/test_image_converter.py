"""Unit tests for image_converter.py (output_format, compression, alpha handling, validation)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from muse2api import image_converter as ic  # noqa: E402


class TestImageConverterValidation(unittest.TestCase):
    def test_normalize_output_format(self):
        self.assertIsNone(ic.normalize_output_format(None))
        self.assertIsNone(ic.normalize_output_format(""))
        self.assertIsNone(ic.normalize_output_format("auto"))
        self.assertIsNone(ic.normalize_output_format(" AUTO "))
        self.assertEqual(ic.normalize_output_format("png"), "png")
        self.assertEqual(ic.normalize_output_format("PNG"), "png")
        self.assertEqual(ic.normalize_output_format("jpg"), "jpeg")
        self.assertEqual(ic.normalize_output_format("JPEG"), "jpeg")
        self.assertEqual(ic.normalize_output_format("webp"), "webp")
        for bad in ("gif", "bmp", "svg", "tiff", "mp4"):
            with self.assertRaises(ValueError):
                ic.normalize_output_format(bad)

    def test_normalize_output_compression(self):
        self.assertEqual(ic.normalize_output_compression(None), 90)
        self.assertEqual(ic.normalize_output_compression(1), 1)
        self.assertEqual(ic.normalize_output_compression(85), 85)
        self.assertEqual(ic.normalize_output_compression(100), 100)
        for bad in (0, -5, 101, "80", True, 85.5):
            with self.assertRaises(ValueError):
                ic.normalize_output_compression(bad)  # type: ignore[arg-type]

    def test_normalize_background(self):
        self.assertIsNone(ic.normalize_background(None))
        self.assertIsNone(ic.normalize_background(""))
        self.assertIsNone(ic.normalize_background("auto"))
        self.assertEqual(ic.normalize_background("transparent"), "transparent")
        self.assertEqual(ic.normalize_background("OPAQUE"), "opaque")
        for bad in ("white", "black", "alpha"):
            with self.assertRaises(ValueError):
                ic.normalize_background(bad)

    def test_resolve_image_output_options_transparent_constraints(self):
        self.assertEqual(
            ic.resolve_image_output_options(None, None, "transparent"),
            ("png", 90, "transparent"),
        )
        self.assertEqual(
            ic.resolve_image_output_options("webp", 80, "transparent"),
            ("webp", 80, "transparent"),
        )
        with self.assertRaises(ValueError):
            ic.resolve_image_output_options("jpeg", 90, "transparent")
        with self.assertRaises(ValueError):
            ic.resolve_image_output_options("jpg", None, "transparent")


class TestImageFileConversion(unittest.TestCase):
    def _make_rgba_png(self, directory: str, name: str = "sample.png") -> str:
        path = os.path.join(directory, name)
        img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        for x in range(8, 24):
            for y in range(8, 24):
                img.putpixel((x, y), (220, 40, 40, 255))
        img.save(path, format="PNG")
        return path

    def test_auto_keeps_original_without_reencoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = self._make_rgba_png(tmp)
            orig_bytes = Path(src).read_bytes()
            res = {"path": src, "filename": "sample.png", "size": len(orig_bytes), "kind": "image"}
            out = ic.convert_image_result(res, output_format=None)
            self.assertIsNot(out, res)
            self.assertEqual(out["filename"], "sample.png")
            self.assertEqual(out["output_format"], "png")
            self.assertEqual(Path(out["path"]).read_bytes(), orig_bytes)

    def test_rgba_png_to_webp_preserves_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = self._make_rgba_png(tmp)
            res = {"path": src, "filename": "sample.png", "size": os.path.getsize(src), "kind": "image"}
            out = ic.convert_image_result(res, output_format="webp", compression=90)
            self.assertTrue(out["filename"].endswith(".webp"))
            self.assertEqual(out["output_format"], "webp")
            self.assertFalse(os.path.exists(src))
            self.assertTrue(os.path.isfile(out["path"]))
            with Image.open(out["path"]) as im:
                self.assertEqual(im.format, "WEBP")
                self.assertIn("A", im.getbands())
                self.assertEqual(im.getpixel((0, 0))[3], 0)
                self.assertGreater(im.getpixel((16, 16))[3], 200)

    def test_rgba_png_to_jpeg_flattens_onto_white(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = self._make_rgba_png(tmp)
            res = {"path": src, "filename": "sample.png", "size": os.path.getsize(src), "kind": "image"}
            out = ic.convert_image_result(res, output_format="jpeg", compression=92)
            self.assertTrue(out["filename"].endswith(".jpg"))
            self.assertEqual(out["output_format"], "jpeg")
            self.assertFalse(os.path.exists(src))
            with Image.open(out["path"]) as im:
                self.assertEqual(im.format, "JPEG")
                self.assertEqual(im.mode, "RGB")
                r, g, b = im.getpixel((0, 0))
                self.assertGreater(r, 240)
                self.assertGreater(g, 240)
                self.assertGreater(b, 240)

    def test_webp_to_png_preserves_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "sample.webp")
            img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
            img.putpixel((16, 16), (10, 200, 30, 255))
            img.save(src, format="WEBP", lossless=True)
            res = {"path": src, "filename": "sample.webp", "size": os.path.getsize(src), "kind": "image"}
            out = ic.convert_image_result(res, output_format="png")
            self.assertTrue(out["filename"].endswith(".png"))
            self.assertEqual(out["output_format"], "png")
            with Image.open(out["path"]) as im:
                self.assertEqual(im.format, "PNG")
                self.assertEqual(im.mode, "RGBA")
                self.assertEqual(im.getpixel((0, 0))[3], 0)
                self.assertEqual(im.getpixel((16, 16))[3], 255)


if __name__ == "__main__":
    unittest.main()
