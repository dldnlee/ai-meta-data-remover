"""Shared types and format dispatch."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import List, Optional


class MetadataError(Exception):
    """The input could not be parsed or cleaned."""


@dataclass(frozen=True)
class Options:
    keep_icc: bool = True          # keep the colour profile (affects rendering)
    keep_orientation: bool = True  # keep an orientation-only EXIF block


@dataclass
class Item:
    """One piece of metadata that was (or would be) removed."""

    where: str                 # e.g. "PNG tEXt 'parameters'"
    size: int                  # bytes
    ai: Optional[str] = None   # label if it looks AI-related
    preview: str = ""


@dataclass
class Result:
    format: str
    data: bytes
    removed: List[Item] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    reencoded: bool = False    # True when pixels were re-encoded (not byte-exact)

    @property
    def ai_count(self) -> int:
        return sum(1 for i in self.removed if i.ai)


def sniff_format(data: bytes) -> Optional[str]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data.startswith(b"\xff\xd8"):
        return "JPEG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF"
    if data[:2] == b"BM":
        return "BMP"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "TIFF"
    return None


def clean_bytes(data: bytes, opts: Optional[Options] = None) -> Result:
    """Strip metadata from an image held in memory."""
    from . import fallback, jpeg, png, webp

    opts = opts or Options()
    fmt = sniff_format(data)
    if fmt == "PNG":
        return png.clean(data, opts)
    if fmt == "JPEG":
        return jpeg.clean(data, opts)
    if fmt == "WEBP":
        return webp.clean(data, opts)
    if fmt in ("GIF", "BMP", "TIFF"):
        return fallback.clean(data, opts)
    raise MetadataError("unsupported or unrecognised image format")
