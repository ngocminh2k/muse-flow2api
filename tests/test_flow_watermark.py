"""Unit tests for flow_watermark.py (RGB/RGBA exact reverse alpha blending, detection, scaling)."""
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

from muse2api import flow_watermark as fw  # noqa: E402


def _stamp_sparkle(im: Image.Image) -> Image.Image:
    """Forward-composite the exact Gemini sparkle onto an RGB or RGBA image for testing."""
    w, h = im.size
    x0, y0, size, r_bytes, a_bytes, _ = fw.get_sparkle_template(w, h)
    has_alpha = "A" in im.getbands()
    out = im.convert("RGBA" if has_alpha else "RGB").copy()
    patch = bytearray(out.crop((x0, y0, x0 + size, y0 + size)).tobytes())
    if has_alpha:
        for i in range(size * size):
            ai = a_bytes[i]
            if ai == 0:
                continue
            af = ai / 255.0
            p = i * 4
            a_bg = patch[p + 3] / 255.0
            a_out = af + a_bg * (1.0 - af)
            lr = r_bytes[i]
            for c in range(3):
                val = (lr * af + patch[p + c] * a_bg * (1.0 - af)) / a_out
                patch[p + c] = min(255, max(0, round(val)))
            patch[p + 3] = min(255, max(0, round(a_out * 255.0)))
        out.paste(Image.frombytes("RGBA", (size, size), bytes(patch)), (x0, y0))
    else:
        for i in range(size * size):
            ai = a_bytes[i]
            if ai == 0:
                continue
            af = ai / 255.0
            p = i * 3
            lr = r_bytes[i]
            for c in range(3):
                val = lr * af + patch[p + c] * (1.0 - af)
                patch[p + c] = min(255, max(0, round(val)))
        out.paste(Image.frombytes("RGB", (size, size), bytes(patch)), (x0, y0))
    return out


class TestFlowWatermark(unittest.TestCase):
    def test_template_geometry_all_native_ratios(self):
        for (w, h), (ex, ey, esz, exact) in (
            ((1344, 756), (1193, 605, 51, True)),
            ((756, 1344), (605, 1193, 51, True)),
            ((1152, 864), (979, 691, 58, True)),
            ((864, 1152), (691, 979, 58, True)),
            ((1024, 1024), (819, 819, 69, True)),
            ((1280, 720), (1136, 576, 49, False)),
            ((640, 360), (568, 288, 25, False)),
        ):
            x0, y0, sz, r_b, a_b, is_exact = fw.get_sparkle_template(w, h)
            self.assertEqual((x0, y0, sz, is_exact), (ex, ey, esz, exact), (w, h))
            self.assertEqual(len(r_b), sz * sz)
            self.assertEqual(len(a_b), sz * sz)

    def test_rgb_roundtrip_exact_recovery(self):
        # Smooth gradient background so quantization error is bounded by <= 2/255.
        w, h = 1344, 756
        base = Image.new("RGB", (w, h), (34, 58, 82))
        watermarked = _stamp_sparkle(base)
        cleaned, changed = fw.remove_gemini_logo_pil(watermarked)
        self.assertTrue(changed)
        self.assertIsNot(cleaned, watermarked)
        # Check center of sparkle matches original (34, 58, 82) within <= 2
        px = cleaned.getpixel((1218, 630))
        for actual, expected in zip(px, (34, 58, 82)):
            self.assertLessEqual(abs(actual - expected), 2)

    def test_rgba_transparent_background_vanishes_completely(self):
        w, h = 1024, 1024
        base = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        # Put an opaque red square in the center (away from sparkle)
        for x in range(400, 600):
            for y in range(400, 600):
                base.putpixel((x, y), (220, 30, 30, 255))
        watermarked = _stamp_sparkle(base)
        self.assertGreater(watermarked.getpixel((853, 853))[3], 70)
        cleaned, changed = fw.remove_gemini_logo_pil(watermarked)
        self.assertTrue(changed)
        # Every pixel in sparkle box must be completely transparent (0, 0, 0, 0)
        box = cleaned.crop((819, 819, 888, 888)).tobytes()
        self.assertEqual(max(box[3::4]), 0)
        # Subject remains untouched
        self.assertEqual(cleaned.getpixel((500, 500)), (220, 30, 30, 255))

    def test_rgba_semi_transparent_overlap_recovery(self):
        w, h = 1152, 864
        base = Image.new("RGBA", (w, h), (40, 120, 200, 128))
        watermarked = _stamp_sparkle(base)
        cleaned, changed = fw.remove_gemini_logo_pil(watermarked)
        self.assertTrue(changed)
        px = cleaned.getpixel((1008, 720))
        for actual, expected in zip(px, (40, 120, 200, 128)):
            self.assertLessEqual(abs(actual - expected), 3)

    def test_unwatermarked_image_is_not_modified(self):
        for mode, color in (("RGB", (60, 90, 120)), ("RGBA", (0, 0, 0, 0)), ("RGBA", (50, 50, 50, 255))):
            im = Image.new(mode, (1344, 756), color)
            cleaned, changed = fw.remove_gemini_logo_pil(im)
            self.assertFalse(changed, (mode, color))
            self.assertEqual(cleaned.getpixel((1218, 630)), color)

    def test_file_roundtrip_atomic_and_preserves_png_alpha(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nb3.png")
            watermarked = _stamp_sparkle(Image.new("RGBA", (1024, 1024), (0, 0, 0, 0)))
            watermarked.save(path, format="PNG")
            changed = fw.remove_gemini_logo_image_file(path)
            self.assertTrue(changed)
            with Image.open(path) as im:
                self.assertEqual(im.mode, "RGBA")
                self.assertEqual(im.getpixel((853, 853))[3], 0)
            # Second run should detect no logo and return False
            self.assertFalse(fw.remove_gemini_logo_image_file(path))


if __name__ == "__main__":
    unittest.main()
