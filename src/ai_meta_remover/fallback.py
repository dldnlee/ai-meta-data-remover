"""Pixel-only re-encode for formats without a dedicated lossless stripper."""

from __future__ import annotations

import io
from typing import List

from . import detect
from .core import Item, MetadataError, Options, Result

_SUPPORTED = {"GIF", "BMP", "TIFF"}
_KEEP_INFO = {"transparency"}


def clean(data: bytes, opts: Options) -> Result:
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover
        raise MetadataError("Pillow is required for GIF/BMP/TIFF files") from exc

    try:
        im = Image.open(io.BytesIO(data))
        fmt = (im.format or "").upper()
        if fmt not in _SUPPORTED:
            raise MetadataError(f"unsupported image format {fmt or '?'}")
        if getattr(im, "n_frames", 1) > 1:
            raise MetadataError(f"multi-frame/animated {fmt} is not supported")
        im.load()
    except MetadataError:
        raise
    except Exception as exc:
        raise MetadataError(f"cannot read image: {exc}") from exc

    removed: List[Item] = []
    keep = set(_KEEP_INFO) | ({"icc_profile"} if opts.keep_icc else set())
    for key, val in im.info.items():
        if key in keep or key in ("dpi", "compression", "duration", "loop", "background"):
            continue
        blob = val if isinstance(val, bytes) else str(val).encode("utf-8", "replace")
        removed.append(Item(f"{fmt} info '{key}'", len(blob),
                            detect.classify(str(key), blob), detect.preview(blob)))
    exif = im.getexif()
    if exif:
        blob = im.info.get("exif") or b""
        removed.append(Item(f"{fmt} EXIF", len(blob), detect.classify(None, blob),
                            detect.preview(blob) or f"{len(exif)} tags"))

    clean_im = im.copy()
    clean_im.info = {k: v for k, v in im.info.items() if k in keep}
    buf = io.BytesIO()
    save_kwargs = {}
    if "icc_profile" in clean_im.info:
        save_kwargs["icc_profile"] = clean_im.info["icc_profile"]
    clean_im.save(buf, format=fmt, **save_kwargs)
    return Result(fmt, buf.getvalue(), removed,
                  [f"{fmt} was re-encoded from decoded pixels"], reencoded=True)
