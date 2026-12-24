"""Image output format conversion and validation helpers (PNG, JPEG, WebP + alpha preservation)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PIL import Image

OUTPUT_FORMATS: dict[str, tuple[str, str]] = {
    "png": ("PNG", ".png"),
    "jpeg": ("JPEG", ".jpg"),
    "webp": ("WEBP", ".webp"),
}

_EXT_TO_FORMAT: dict[str, str] = {
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".webp": "webp",
    ".gif": "gif",
    ".avif": "avif",
}


def normalize_output_format(value: str | None) -> str | None:
    """Return 'png', 'jpeg', 'webp', or None (keep original). Raises ValueError on unsupported values."""
    if value is None:
        return None
    cleaned = str(value).strip().lower()
    if cleaned in ("", "auto"):
        return None
    if cleaned == "jpg":
        return "jpeg"
    if cleaned not in OUTPUT_FORMATS:
        raise ValueError("output_format must be auto, png, jpeg, or webp")
    return cleaned


def normalize_output_compression(value: int | None) -> int:
    """Validate JPEG/WebP quality (1..100, default 90)."""
    if value is None:
        return 90
    if type(value) is not int or not 1 <= value <= 100:
        raise ValueError("output_compression must be an integer from 1 to 100")
    return value


def normalize_background(value: str | None) -> str | None:
    """Return 'transparent', 'opaque', or None (auto)."""
    if value is None:
        return None
    cleaned = str(value).strip().lower()
    if cleaned in ("", "auto"):
        return None
    if cleaned not in ("transparent", "opaque"):
        raise ValueError("background must be auto, transparent, or opaque")
    return cleaned


def resolve_image_output_options(
    output_format: str | None,
    output_compression: int | None,
    background: str | None,
) -> tuple[str | None, int, str | None]:
    """Validate and reconcile (output_format, output_compression, background) together."""
    fmt = normalize_output_format(output_format)
    comp = normalize_output_compression(output_compression)
    bg = normalize_background(background)
    if bg == "transparent":
        if fmt == "jpeg":
            raise ValueError("background='transparent' is incompatible with output_format='jpeg'; use png or webp")
        if fmt is None:
            fmt = "png"
    return fmt, comp, bg


def detect_format_from_name(filename: str) -> str:
    return _EXT_TO_FORMAT.get(Path(filename).suffix.lower(), "png")


def _prepare_for_save(im: Image.Image, target_format: str) -> Image.Image:
    has_alpha = "A" in im.getbands() or (im.mode == "P" and "transparency" in im.info)
    if target_format == "jpeg":
        if has_alpha:
            rgba = im.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, (255, 255, 255))
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            return canvas
        return im.convert("RGB") if im.mode != "RGB" else im.copy()
    if im.mode == "P" and has_alpha:
        return im.convert("RGBA")
    if im.mode not in ("RGB", "RGBA", "L", "LA"):
        return im.convert("RGBA" if has_alpha else "RGB")
    return im.copy()


def convert_image_result(
    res: dict[str, Any],
    output_format: str | None = None,
    compression: int = 90,
) -> dict[str, Any]:
    """Convert a generated media file on disk to target format, returning a new metadata dict."""
    src_path = str(res["path"])
    filename = str(res["filename"])
    src_fmt = detect_format_from_name(filename)

    if output_format is None:
        return {**res, "output_format": src_fmt}

    pil_format, new_ext = OUTPUT_FORMATS[output_format]
    with Image.open(src_path) as im:
        actual_fmt = (im.format or "").upper()
        if actual_fmt == pil_format and Path(filename).suffix.lower() == new_ext:
            if output_format == "png":
                return {**res, "output_format": output_format}
        converted = _prepare_for_save(im, output_format)

    stem = Path(filename).stem
    new_name = f"{stem}{new_ext}"
    directory = os.path.dirname(src_path)
    dst_path = os.path.join(directory, new_name)
    tmp_path = os.path.join(directory, f".{stem}.{os.getpid()}.tmp{new_ext}")

    save_kwargs: dict[str, Any] = {}
    if output_format == "jpeg":
        save_kwargs = {"quality": compression, "optimize": True}
    elif output_format == "webp":
        save_kwargs = {"quality": compression, "method": 4}
    else:
        save_kwargs = {"optimize": True}

    try:
        converted.save(tmp_path, format=pil_format, **save_kwargs)
        os.replace(tmp_path, dst_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise

    if os.path.abspath(src_path) != os.path.abspath(dst_path) and os.path.exists(src_path):
        try:
            os.remove(src_path)
        except OSError:
            pass

    return {
        **res,
        "path": dst_path,
        "filename": new_name,
        "size": os.path.getsize(dst_path),
        "output_format": output_format,
    }
