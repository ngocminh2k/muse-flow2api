"""Deterministic visible Gemini sparkle logo removal for Google Flow images and videos.

Removes ONLY the visible 4-pointed Gemini sparkle overlay stamped by Google Flow
at (W - 0.2 * min(W, H), H - 0.2 * min(W, H)) using exact Porter-Duff reverse alpha
blending (preserving RGB details, RGBA transparency, audio, and invisible SynthID).

Zero heavy dependencies: uses only Pillow (for images & mask synthesis) and
ffmpeg/ffprobe (for videos).
"""
from __future__ import annotations

import base64
import json
import math
import os
import shutil
import subprocess
import tempfile
import zlib
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageFilter

# Ground-truth (R, A) sparkle masks extracted from lossless transparent Google Flow PNGs:
#   756  -> 51x51 (16:9 1344x756 and 9:16 756x1344)
#   864  -> 58x58 (4:3 1152x864 and 3:4 864x1152)
#   1024 -> 69x69 (1:1 1024x1024; also master template for affine scaling to arbitrary sizes)
_TEMPLATES_ZLIB_B64: dict[int, tuple[int, str]] = {
    756: (
        51,
        "eNrNlk9PGkEYxpcFRMQVEGRFqWIUtJYqYgqCYPmzuy67zMWLp3qAmFjP3urdxMT4EdrPYKIHL6ZH48VTy8E06cVw8GKqF2MzFVZxgZ3dmaYmfc7zy8w887zvOxSlrQuYoshU/Q2vc2RIDUIovDTy9e4BqRKd7AbWtUJAHNw3kLM8NsHAR63hEs4vT8hJFhMZhE1t4hGe/WfkKI1D+HYhJGP8O7BFR4uGSBq2ac+IYLfbkYOYAfEJduhwRvdU21BDx+kI0qsdiNBpGPEeuxCp8xGtlPj3oY6qfrYjiZ+hga4YpjXtEEduVQ3e3GMhtzeKDdVa7Q7i6qpW46iLe0imSxkSazV1TUhseamcIFSx11cEYaDhQG7lDAv4sKJ6mvzaidH6X2vt/Sa7eaTr02ZZK/mHaOJnGVEtyH1+rKMKZnFPM2vf9zZ0yjKmsdG3in7xzxx37FH5902Jipy23XzDuF2Gz1vcXcdpyiOqyF2W8Vq//xn5iDlf2KtmrsovN/go6i8Q961SHy8796lw3YEK8/99eyjuEm4NEP7h5FUvIUGlCk5CwsWVglYyJCSCOQcZkpQB309E9PEAEJ5sUgIALJAYYMuXHpBiwIxN0OMyqCuKHTKTPVdqIDz2bSwR8Ki4G48wD4pPyHK4G+tYvSnQ1NIwhgOmnqlnAshxj8nY35CoQoAU7TO8eoAHLRKm7QaEPwPaxE3qMl3DHcQDM+WgkTfvHisADRXnXQgPaGZ6GWhKSri0YmCy+OISQImf6OrYiHa+4YCO5Ewv3QrZxvPAQPKsQ8U4Zzi5ZISAkhT1KfFxhzKCZAw0bBDfR1grleJEvPXKTkUh4+UIACVBrGt0riBjr5cSIa+Vsjr6R2MCFpAN+xibEh4rMxTlDU1eCHpsKpvNTCAh6QJLYbelveL7X+fQRvGzPptGyuwBVMjk7ASio9GeeVHTptSrLmSXdEU0sim+Y2mdsrRPdjDivEe/+O1TbWUmxT1GLaYn2pIFOT1k3PqYpDp12RELxqTwqKpNnLBgNf5g83lKMcxBZo0/IQU/7hDzPjogj1mwB9+swiy48cerQ7lN0IKPmJL1bZIukrnvq+czbCNBzIUSWB4wkSDU2yJIkH0tKVYAIRsZYl0SvDThH87LIn8WfwDmf8zf",
    ),
    864: (
        58,
        "eNq9l01sGlcQx1k+DMEGDEv9AThesI2NbEggsCJ2AhgCu+zui5Szj7nlFpcc01ubG4fKUqxUVlW5qRqUVDnUrVxfckgiq6nUW5rGp6iWHFWJUh+SRv7Ili/jBd7uvreK+j/Aatnfzrx5M28GnU5Wl8XdEZ0WXXkm7j9OaCHLYlUMwoPfaSZb+qbxFa7UyJIP39l1sa5FPGpVA/n90cWd1w1y61oFz6rjL7GpFYSnJS8fuvrmiHx0SZ384fhyVmzpcBPHVzN7TIq/uap3vkUkF15JyL0tL3rGPhWlOnhIo4K/ix26n0UjfxG79CkKZ6R/7SaXJhBA/44I0W2bKknvHMDIt2tqwdl4IsK1u7FBY0VVJsI3OzJn4akcdFj/vJuG2huaZV+JKvppNgkpq6siit5FHB3gne03SsDh0cWHne0rEiy8vv5aRNbzn5ea8SyXKyKeXpbL5Zzu8jO4W2q6lxG1anV3HxdpuPX+1shjbSZvuHQJhilhMQfic4ZhAvXw+hYXt9DJHxcXpJlwbeURUmz3KyvFzvS7tPlkT83c35sPPLCcd20dKIPvl+XK0/tQmfyClGt8Ovq+EvhZQOFQyJaWZPLwRakUUD6JJm6/hRbIdfVj07b2Tzf44rrWM75UrX3NJIq6IrxXjypK28/ebU+AzwPIDTS9Jk25ZRKj3UvmBBEyJ3wtTybffThKhf0HMnMhXJZIqxdWPJCR8kuFSWpbeZK6qdDW/myeAMX/adasaellDfxjAfbb8keaxj8ueaiNzN0T/70hk7EqC82s3nLBf/lKxagnlzZr+o9kCXLMgFELScYAFzyB8KC+88bJNBDOOnBsNV9hCLEAFIf0+M464qCqoBWPqhnyp2vk+SFMV6tDYJyrkcVxE6a/el8G1BUn8aJLmGm2QeamerBIk5cBTZ0bxPGVcF4QjsjCKT1st2Vkn2mBQJgfQU9B42geHIub6zeggp6kBARC8bSdQCMHEkXQJnayDyk61jMs6FAugFCoRE+4ALqUotSXag0zQjfJp9RaqJ6MFiBgNcCZmT6lPe3xnGEAXHw+LNmcjpcQfaPJIpy7WN0cJjIML1a92RGa54GSzo/ZIB7re6lzylytWpN2Y2dSmH00qwBebK02Qkqz2OicojMsQFIhFRlpZpSFHJ1O5HiArMJcdNLjMOk8wViG73ZLUUJhNuJ35jigSex0huEFPKbmFs/lQ5ZPgkkG057Axqh+k854wjE4QbPoHJOg3DZzIxP1VvdYPIdmLh2h3G3FanIHk5xqbLks7bd1VaqBpFV2VWDmJu3QUjP4M7xiXKJu2UPPfkohUoVxeG3Xb+r7p/NyS0z5rEqHgsE+nuJhecjQwyaVQ9dMpSD5yMQROrAhkO6KE0+jte5QV1LMe9G6mWWmI8IFCnEWI1yn2/zlxqwEYgs1Dp+VViJtJZAbqIU6PumF9KABo933xltbk59BmPQk/g4UmqkgxCyqT7cFyRRp9sI0RUAMKbyGIFMNMmJDm0wl/sbqm5o9iROehqi60agTf0rtjVY3hh8zY/pa0xQHhAukToO8c4CP2bSQjgjgKU1/O0wBNi83t6ks1DkdMimA/wE2DFjH",
    ),
    1024: (
        69,
        "eNrtmktME1sYgKelr2lpy6MPKLcPoJS2FBBKgdJa+mZeBzfEBCML2LsgQWOMuiIxmJgYF0RccePC68KNC+PCBTFGjYQEN9co3J3JZQEGJSTXaDJ3QB6lnenMmdOE5OZ++345j///z/9PimHlGWPZuxgi409ZduWaDU2yyHKs+f8bEuv5l3uSjStBBMngJvuLGQRJtAKSxPzugeTZBdmSWfaIJeMpSmqvLh9LPi+EZUmcq2wh46cmIZ5vn5AsT8M78g/ZIt5ONEA6Gl+wJXw7Bxlm77ZLJT8/XIKSAJaXORiHa5pf8ntQK11ye4tfsrPklryO2x9YAb48Sks709HpLVaYB6OjjeKSd6wYY6Ix9mJbVLIiErvEQ1YCryftwrnvdD5nJbE16hRKgaurq9vSJD8+rT7mW0xidnaZhWDj3uxE0fsSjc6z0LyKRlsKJOc3N3fhJd83N+8cvvuLi4svWZl85H5804SNPWUR+TTlYSvAVCUkk3dXUBV/Lwxg19bX1zfkCr5yP35Sj2E2v99/Ra7kD+7HnoNrDs7MPIM3/Hl5Jn8yaC8sLX2GMey8WbpVmjxG4wKM5L2fv08Ij49LzMGvN8YJvWBJmX4rxfHXfW/Z0jbx7aeoY3depMY2nPsgKrnuE632l+YWd8oYXszNdUp5eYJLX4QU/6xdlPgCat2PhCRrSbPktzj9QGAvF80QbcFoBVqLykiwMZ4ys3u9E7Jpm35dEqfzPuj2cXLrx8l8uS+jj7WPfjohueE9tba84XFB6d15T8gbM+z3jiVv/Kc6NE28+n5Yk29VYJC8fNojbcudj/tx9jj//weHY26ucb3DEw+axMR1QQv1qN+DPFNTA6gOzJbJ+FAdWjdBdOmVaJKaIAADNhWapKkfgIRXiyZpSwGQj+hRFEpNNwkAnayrQpCo6gcBR86NshTcl9yTkBGE74bK2ujInoTONsu/H9xFgF+EqhWyozVMHUhiHpnxplB7M8yBJN9nkrehKmsfOCLdbJAl0fUTxxJiyCLHYXCn6GMJPeI3y9hMwyAJChlqVsPekMLgByehInVqyDDTBZJFEiYXqYG7Z4P3LFUkAXQ+UAvj0DhSJCiBSfl0EMfiiNCABybu1UhfRzgHeCFiLdXS7kXfGBFwcEUh1mqukrAllSdBA2GyZ6pFy5zKFIgTTBkJlQ5bRXJRbw8kKVAWeuSM0yy8GIVK6+wjGSBK0m8WTAG8sTtBSHAAKjfk0fJZlLitfSBLAWmQsUCTseholGpDnSucARCQ0TaLQVN4NlprZ4KgGBgJQ5PJkOOw3GlrHO090QwJoKHSsV6/y6JXYDZ3RyRDA5lQuWhXq12XIQAidNaRJSsg8XX1J3KUXAFDpaI97WYMt3nDiRxByzGMpONBh5ELO6VKi9e6upPwEuKsz2rQqQ8Lb5W+3h2K5aHuZbjH6zAV1X9VdXNvkpYab2R2qL2e5wVRKHFnRuIJ08OBOhV/Hitxe8dZKYpkF7cR4SJZ6x3I02J3EgtY1CLlMZIvezAMmXLhYrVeZenMlrPkwlZc/DVVWfxxwXyiU50NVZJeQZ03JnBLdCYk9TlWaFpi/JJUqFp6b13dmuZZCzPSXQvTnxtDKbr0XgYccE2OtrfkcKlUowayVbL3FBfueBMO2xFrnfGTNS/ToYHvqo3H/fT+ifTa5TTUxr58YcPmUmNyJiZPQbRkgyZ5044xdHQq1KBB5gSnbIoeBstwu+wp0Nh2uJSeetlDk8qa3l8Kk29VY7IxRvYviOxD+QOK9rf4/tzlNSJIqvRhZq8S2RB2wxHi8pAYRBrzMczNBVwyoEOTWLoAiDah7QbDW2m6x4T4EUbRkMu1KzBEcIdDfAz9F6IK2DA=",
    ),
}

_MIN_DIMENSION = 120


@lru_cache(maxsize=8)
def _load_ground_truth(min_dim: int) -> tuple[int, bytes, bytes]:
    size, b64 = _TEMPLATES_ZLIB_B64[min_dim]
    raw = zlib.decompress(base64.b64decode(b64))
    half = size * size
    return size, raw[:half], raw[half:]


@lru_cache(maxsize=32)
def get_sparkle_template(width: int, height: int) -> tuple[int, int, int, bytes, bytes, bool]:
    """Return (x0, y0, size, logo_r_bytes, alpha_bytes, is_exact) for the Gemini sparkle."""
    m = min(width, height)
    x0 = round(width - 0.2 * m)
    y0 = round(height - 0.2 * m)
    if m in _TEMPLATES_ZLIB_B64:
        size, r_bytes, a_bytes = _load_ground_truth(m)
        return x0, y0, size, r_bytes, a_bytes, True

    base_size, base_r, base_a = _load_ground_truth(1024)
    size = math.ceil(m / 15.0) + (1 if m % 15 == 0 else 0)
    scale = 1024.0 / float(m)
    r_img = Image.frombytes("L", (base_size, base_size), base_r)
    a_img = Image.frombytes("L", (base_size, base_size), base_a)
    r_scaled = r_img.transform(
        (size, size),
        Image.Transform.AFFINE,
        (scale, 0.0, 0.0, 0.0, scale, 0.0),
        resample=Image.Resampling.BICUBIC,
    )
    a_scaled = a_img.transform(
        (size, size),
        Image.Transform.AFFINE,
        (scale, 0.0, 0.0, 0.0, scale, 0.0),
        resample=Image.Resampling.BICUBIC,
    )
    return x0, y0, size, r_scaled.tobytes(), a_scaled.tobytes(), False


def _boundary_gradient_rgb(buf: bytes | bytearray, size: int, a_bytes: bytes) -> float:
    """Mean L1 RGB gradient across pixels adjacent to the star boundary (0 < a < 77)."""
    total = 0.0
    count = 0
    for y in range(1, size - 1):
        row_off = y * size
        for x in range(1, size - 1):
            idx = row_off + x
            av = a_bytes[idx]
            if not (
                0 < av < 77
                or (av == 0 and (a_bytes[idx - 1] > 15 or a_bytes[idx + 1] > 15
                                 or a_bytes[idx - size] > 15 or a_bytes[idx + size] > 15))
            ):
                continue
            p = idx * 3
            r0, g0, b0 = buf[p], buf[p + 1], buf[p + 2]
            pr = (idx + 1) * 3
            pd = (idx + size) * 3
            total += (
                abs(r0 - buf[pr]) + abs(g0 - buf[pr + 1]) + abs(b0 - buf[pr + 2])
                + abs(r0 - buf[pd]) + abs(g0 - buf[pd + 1]) + abs(b0 - buf[pd + 2])
            )
            count += 1
    return total / max(count, 1)


def _unblend_rgb_patch(
    patch_bytes: bytes,
    size: int,
    r_bytes: bytes,
    a_bytes: bytes,
    alpha_mul: float = 1.0,
) -> bytearray:
    out = bytearray(patch_bytes)
    n = size * size
    for i in range(n):
        ai = a_bytes[i]
        if ai == 0:
            continue
        af = min(0.95, (ai / 255.0) * alpha_mul)
        inv = 1.0 / (1.0 - af)
        sub = af * r_bytes[i]
        p = i * 3
        r = round((patch_bytes[p] - sub) * inv)
        g = round((patch_bytes[p + 1] - sub) * inv)
        b = round((patch_bytes[p + 2] - sub) * inv)
        out[p] = 0 if r < 0 else (255 if r > 255 else r)
        out[p + 1] = 0 if g < 0 else (255 if g > 255 else g)
        out[p + 2] = 0 if b < 0 else (255 if b > 255 else b)
    return out


def _unblend_rgba_patch(
    patch_bytes: bytes,
    size: int,
    r_bytes: bytes,
    a_bytes: bytes,
) -> bytearray:
    """Exact Porter-Duff src-over inverse for RGBA images (transparent, semi-transparent, or opaque)."""
    out = bytearray(patch_bytes)
    n = size * size
    for i in range(n):
        ai = a_bytes[i]
        if ai == 0:
            continue
        p = i * 4
        a_out_u8 = patch_bytes[p + 3]
        af = ai / 255.0
        one_minus_af = 1.0 - af
        a_out = a_out_u8 / 255.0
        a_bg = (a_out - af) / one_minus_af
        if a_bg <= (0.5 / 255.0):
            out[p] = 0
            out[p + 1] = 0
            out[p + 2] = 0
            out[p + 3] = 0
            continue
        if a_bg > 1.0:
            a_bg = 1.0
        logo_r = r_bytes[i]
        if a_out_u8 == 255:
            inv = 1.0 / one_minus_af
            sub = af * logo_r
            r = round((patch_bytes[p] - sub) * inv)
            g = round((patch_bytes[p + 1] - sub) * inv)
            b = round((patch_bytes[p + 2] - sub) * inv)
            out[p] = 0 if r < 0 else (255 if r > 255 else r)
            out[p + 1] = 0 if g < 0 else (255 if g > 255 else g)
            out[p + 2] = 0 if b < 0 else (255 if b > 255 else b)
            out[p + 3] = 255
        else:
            denom = a_bg * one_minus_af
            sub = af * logo_r
            r = round((patch_bytes[p] * a_out - sub) / denom)
            g = round((patch_bytes[p + 1] * a_out - sub) / denom)
            b = round((patch_bytes[p + 2] * a_out - sub) / denom)
            out[p] = 0 if r < 0 else (255 if r > 255 else r)
            out[p + 1] = 0 if g < 0 else (255 if g > 255 else g)
            out[p + 2] = 0 if b < 0 else (255 if b > 255 else b)
            out[p + 3] = min(255, max(1, round(a_bg * 255.0)))
    return out


def _detect_sparkle_rgb(
    patch_bytes: bytes,
    unblended_bytes: bytearray,
    size: int,
    a_bytes: bytes,
) -> bool:
    """Verify the Gemini sparkle is genuinely present in an RGB patch (avoids false positives)."""
    n = size * size
    lumas = [(patch_bytes[i * 3] + patch_bytes[i * 3 + 1] + patch_bytes[i * 3 + 2]) / 3.0 for i in range(n)]
    in_sum = 0.0
    in_cnt = 0
    out_sum = 0.0
    out_cnt = 0
    for i, av in enumerate(a_bytes):
        if av >= 70:
            in_sum += lumas[i]
            in_cnt += 1
        elif av == 0:
            out_sum += lumas[i]
            out_cnt += 1
    if in_cnt == 0 or out_cnt == 0:
        return False

    in_mean = in_sum / in_cnt
    out_mean = out_sum / out_cnt
    # Pure-white corner: unblending is a no-op anyway, skip cleanly.
    if in_mean > 252.0 and out_mean > 252.0:
        return False

    mean_l = sum(lumas) / n
    mean_a = sum(a_bytes) / n
    num = 0.0
    den_l = 0.0
    den_a = 0.0
    for i in range(n):
        dl = lumas[i] - mean_l
        da = a_bytes[i] - mean_a
        num += dl * da
        den_l += dl * dl
        den_a += da * da
    if den_l <= 1e-6 or den_a <= 1e-6:
        return False
    ncc = num / math.sqrt(den_l * den_a)

    grad_before = _boundary_gradient_rgb(patch_bytes, size, a_bytes)
    grad_after = _boundary_gradient_rgb(unblended_bytes, size, a_bytes)

    if grad_before <= 1e-6:
        return False
    if ncc >= 0.35 and grad_after <= grad_before * 0.98:
        return True
    if ncc >= 0.22 and grad_after <= grad_before * 0.72:
        return True
    return False


def _detect_sparkle_rgba(patch_bytes: bytes, size: int, a_bytes: bytes) -> tuple[bool, bool]:
    """Return (is_transparent_region, sparkle_present) for an RGBA patch."""
    non_opaque = 0
    in_cnt = 0
    in_alpha_hits = 0
    out_alpha_sum = 0
    out_cnt = 0
    in_alpha_sum = 0
    n = size * size
    for i in range(n):
        a_out = patch_bytes[i * 4 + 3]
        if a_out < 255:
            non_opaque += 1
        av = a_bytes[i]
        if av >= 70:
            in_cnt += 1
            in_alpha_sum += a_out
            if a_out >= 65:
                in_alpha_hits += 1
        elif av == 0:
            out_cnt += 1
            out_alpha_sum += a_out
    if non_opaque == 0:
        return False, False
    if in_cnt == 0 or out_cnt == 0:
        return True, False
    # On a transparent or semi-transparent background, a stamped sparkle guarantees
    # interior alpha >= ~77 everywhere inside the star and strictly higher than exterior.
    in_mean_a = in_alpha_sum / in_cnt
    out_mean_a = out_alpha_sum / out_cnt
    if in_alpha_hits >= in_cnt * 0.90 and (in_mean_a - out_mean_a) >= 20.0:
        return True, True
    return True, False


def remove_gemini_logo_pil(im: Image.Image, *, force: bool = False) -> tuple[Image.Image, bool]:
    """Return a NEW image with the visible Gemini sparkle logo removed, plus a boolean flag."""
    w, h = im.size
    if min(w, h) < _MIN_DIMENSION:
        return im.copy(), False

    x0, y0, size, r_bytes, a_bytes, is_exact = get_sparkle_template(w, h)
    if x0 < 0 or y0 < 0 or x0 + size > w or y0 + size > h:
        return im.copy(), False

    has_alpha = "A" in im.getbands() or (im.mode == "P" and "transparency" in im.info)
    work = im.convert("RGBA" if has_alpha else "RGB")
    patch = work.crop((x0, y0, x0 + size, y0 + size))
    patch_bytes = patch.tobytes()

    if has_alpha:
        is_trans, detected = _detect_sparkle_rgba(patch_bytes, size, a_bytes)
        if is_trans:
            if not force and not detected:
                return im.copy(), False
            cleaned_bytes = _unblend_rgba_patch(patch_bytes, size, r_bytes, a_bytes)
            cleaned_patch = Image.frombytes("RGBA", (size, size), bytes(cleaned_bytes))
            out = work.copy()
            out.paste(cleaned_patch, (x0, y0))
            return out, True
        # Fully opaque RGBA image: run RGB detection on RGB channels, preserve A=255
        rgb_patch_bytes = patch.convert("RGB").tobytes()
        un_rgb = _unblend_rgb_patch(rgb_patch_bytes, size, r_bytes, a_bytes)
        if not force and not _detect_sparkle_rgb(rgb_patch_bytes, un_rgb, size, a_bytes):
            return im.copy(), False
        cleaned_bytes = _unblend_rgba_patch(patch_bytes, size, r_bytes, a_bytes)
        cleaned_patch = Image.frombytes("RGBA", (size, size), bytes(cleaned_bytes))
        out = work.copy()
        out.paste(cleaned_patch, (x0, y0))
        return out, True

    un_rgb = _unblend_rgb_patch(patch_bytes, size, r_bytes, a_bytes)
    if not force and not _detect_sparkle_rgb(patch_bytes, un_rgb, size, a_bytes):
        return im.copy(), False

    cleaned_patch = Image.frombytes("RGB", (size, size), bytes(un_rgb))
    out = work.copy()
    out.paste(cleaned_patch, (x0, y0))

    # For non-exact scaled resolutions (e.g. lossy 512px WebP fallback), gently blend ONLY
    # the 1px anti-aliased outline ring to erase any residual subpixel hairline.
    if not is_exact:
        pad = 3
        rx0, ry0 = max(0, x0 - pad), max(0, y0 - pad)
        rx1, ry1 = min(w, x0 + size + pad), min(h, y0 + size + pad)
        roi = out.crop((rx0, ry0, rx1, ry1))
        blurred = roi.filter(ImageFilter.GaussianBlur(0.9))
        ring_vals = bytearray(size * size)
        for i, av in enumerate(a_bytes):
            if 2 <= av <= 72:
                # Peak at mid-edge (av ~ 38), zero in interior (av >= 73) and exterior (av <= 1)
                dist = abs(av - 38) / 36.0
                ring_vals[i] = max(0, min(255, round((1.0 - dist) * 180)))
        ring_mask = Image.frombytes("L", (size, size), bytes(ring_vals)).filter(
            ImageFilter.GaussianBlur(0.6)
        )
        blended_patch = Image.composite(
            blurred.crop((x0 - rx0, y0 - ry0, x0 - rx0 + size, y0 - ry0 + size)),
            cleaned_patch,
            ring_mask,
        )
        out.paste(blended_patch, (x0, y0))

    return out, True


def remove_gemini_logo_image_file(path: str, *, force: bool = False) -> bool:
    """Remove visible Gemini logo from an image file on disk atomically. Returns True if modified."""
    p = Path(path)
    with Image.open(p) as im:
        orig_format = (im.format or "PNG").upper()
        cleaned, changed = remove_gemini_logo_pil(im, force=force)
    if not changed:
        return False

    ext = p.suffix or ".png"
    tmp_path = p.with_name(f".{p.stem}.{os.getpid()}.delogo{ext}")
    save_kwargs: dict[str, object] = {}
    if orig_format == "JPEG":
        if cleaned.mode != "RGB":
            cleaned = cleaned.convert("RGB")
        save_kwargs = {"quality": 95, "optimize": True}
    elif orig_format == "WEBP":
        save_kwargs = {"lossless": True} if "A" in cleaned.getbands() else {"quality": 95, "method": 4}
    else:
        orig_format = "PNG"
        save_kwargs = {"optimize": True}
    try:
        cleaned.save(tmp_path, format=orig_format, **save_kwargs)
        os.replace(tmp_path, p)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return True


def _probe_video(path: str, ffprobe_bin: str) -> tuple[int, int, float]:
    out = subprocess.check_output(
        [
            ffprobe_bin,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            path,
        ],
        timeout=15,
    )
    info = json.loads(out)
    vstreams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    if not vstreams:
        return 0, 0, 0.0
    w = int(vstreams[0].get("width") or 0)
    h = int(vstreams[0].get("height") or 0)
    try:
        dur = float(info.get("format", {}).get("duration") or 0.0)
    except (ValueError, TypeError):
        dur = 0.0
    return w, h, dur


def _build_video_masks(width: int, height: int) -> tuple[int, int, int, int, Image.Image, Image.Image]:
    """Build even-aligned ROI (rx, ry, rw, rh) plus alpha & edge-ring RGB mask PNGs for ffmpeg."""
    m = min(width, height)
    x0, y0, size, _r_bytes, a_bytes, _is_exact = get_sparkle_template(width, height)
    sigma = 0.5 if m >= 600 else 1.0
    a_img = Image.frombytes("L", (size, size), a_bytes).filter(ImageFilter.GaussianBlur(sigma))
    a_blur = a_img.tobytes()

    # Empirically calibrated for H.264/YUV420p Flow videos (k = 0.85 against L = 255).
    alpha_vals = bytearray(size * size)
    ring_vals = bytearray(size * size)
    for i, av in enumerate(a_blur):
        scaled = min(240, round(av * 0.85))
        alpha_vals[i] = scaled
        af = scaled / 255.0
        if 0.005 < af < 0.26:
            w_ring = max(0.0, 1.0 - abs(af - 0.13) / 0.13)
            ring_vals[i] = min(255, round(w_ring * 255.0))

    ring_img = Image.frombytes("L", (size, size), bytes(ring_vals)).filter(ImageFilter.GaussianBlur(0.8))
    alpha_l = Image.frombytes("L", (size, size), bytes(alpha_vals))

    # Even coordinates & dimensions required by yuv420p crop/overlay.
    pad = 6
    rx = max(0, ((x0 - pad) // 2) * 2)
    ry = max(0, ((y0 - pad) // 2) * 2)
    rx2 = min(width, ((x0 + size + pad + 1) // 2) * 2)
    ry2 = min(height, ((y0 + size + pad + 1) // 2) * 2)
    rw = max(2, ((rx2 - rx) // 2) * 2)
    rh = max(2, ((ry2 - ry) // 2) * 2)
    ox = x0 - rx
    oy = y0 - ry

    a_canvas = Image.new("L", (rw, rh), 0)
    a_canvas.paste(alpha_l, (ox, oy))
    r_canvas = Image.new("L", (rw, rh), 0)
    r_canvas.paste(ring_img, (ox, oy))
    return rx, ry, rw, rh, a_canvas.convert("RGB"), r_canvas.convert("RGB")


def _video_has_sparkle(path: str, ffmpeg_bin: str, width: int, height: int, duration: float, tmpdir: str) -> bool:
    """Fast 2-frame check so Flow videos without a visible sparkle skip re-encoding."""
    x0, y0, size, _r_bytes, a_bytes, _ = get_sparkle_template(width, height)
    if x0 < 0 or y0 < 0 or x0 + size > width or y0 + size > height:
        return False
    m = min(width, height)
    sigma = 0.5 if m >= 600 else 1.0
    a_soft = Image.frombytes("L", (size, size), a_bytes).filter(ImageFilter.GaussianBlur(sigma)).tobytes()
    white_r = bytes([255] * (size * size))

    timestamps = [min(0.8, max(0.0, duration * 0.25))]
    if duration >= 2.0:
        timestamps.append(min(2.0, duration * 0.65))

    for idx, ts in enumerate(timestamps):
        frame_path = os.path.join(tmpdir, f"probe-{idx}.png")
        res = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-ss",
                f"{ts:.2f}",
                "-i",
                path,
                "-frames:v",
                "1",
                frame_path,
            ],
            capture_output=True,
            timeout=15,
        )
        if res.returncode != 0 or not os.path.isfile(frame_path):
            continue
        with Image.open(frame_path) as frame:
            patch = frame.convert("RGB").crop((x0, y0, x0 + size, y0 + size)).tobytes()
        un = _unblend_rgb_patch(patch, size, white_r, a_soft, alpha_mul=0.85)
        if _detect_sparkle_rgb(patch, un, size, a_soft):
            return True
    return False


def remove_gemini_logo_video_file(path: str, *, force: bool = False) -> bool:
    """Remove visible Gemini sparkle logo from a Flow MP4 video via ffmpeg reverse-alpha blend."""
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffmpeg_bin or not ffprobe_bin:
        return False

    w, h, dur = _probe_video(path, ffprobe_bin)
    if min(w, h) < _MIN_DIMENSION:
        return False

    p = Path(path)
    with tempfile.TemporaryDirectory(prefix="flow-delogo-") as tmp:
        if not force and not _video_has_sparkle(path, ffmpeg_bin, w, h, dur, tmp):
            return False

        rx, ry, rw, rh, alpha_rgb, ring_rgb = _build_video_masks(w, h)
        alpha_png = os.path.join(tmp, "alpha.png")
        ring_png = os.path.join(tmp, "ring.png")
        alpha_rgb.save(alpha_png, format="PNG")
        ring_rgb.save(ring_png, format="PNG")

        out_tmp = p.with_name(f".{p.stem}.{os.getpid()}.delogo{p.suffix or '.mp4'}")
        filter_complex = (
            f"[0:v]split[base][roi];"
            f"[roi]crop={rw}:{rh}:{rx}:{ry},format=gbrp[c];"
            f"[1:v]format=gbrp[am];"
            f"[2:v]format=gbrp[rm];"
            f"[c][am]blend=all_expr='clip((A-B)*255/max(255-B,1),0,255)':shortest=1[un];"
            f"[un]split[u1][u2];"
            f"[u2]gblur=sigma=1.1[ub];"
            f"[u1][ub][rm]maskedmerge[clean];"
            f"[base][clean]overlay={rx}:{ry}:shortest=1,format=yuv420p[out]"
        )
        try:
            res = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    path,
                    "-loop",
                    "1",
                    "-i",
                    alpha_png,
                    "-loop",
                    "1",
                    "-i",
                    ring_png,
                    "-filter_complex",
                    filter_complex,
                    "-map",
                    "[out]",
                    "-map",
                    "0:a?",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "18",
                    "-preset",
                    "fast",
                    "-c:a",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(out_tmp),
                ],
                capture_output=True,
                timeout=max(60, int(dur * 10) + 30),
            )
            if res.returncode != 0 or not out_tmp.is_file() or out_tmp.stat().st_size == 0:
                out_tmp.unlink(missing_ok=True)
                return False
            os.replace(out_tmp, p)
        except Exception:
            out_tmp.unlink(missing_ok=True)
            raise
    return True


def remove_gemini_logo_file(path: str, kind: str = "image", *, force: bool = False) -> bool:
    """Dispatch visible Gemini logo removal for a saved Flow image or video file."""
    if kind == "video":
        return remove_gemini_logo_video_file(path, force=force)
    return remove_gemini_logo_image_file(path, force=force)
