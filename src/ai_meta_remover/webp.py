"""Lossless WebP metadata stripping (RIFF chunk level)."""

from __future__ import annotations

import struct
from typing import List, Optional, Tuple

from . import detect
from .core import Item, MetadataError, Options, Result
from .exif import build_orientation_exif, read_orientation

# Chunks needed to decode/render. EXIF, XMP, C2PA and unknown chunks are dropped.
_KEEP = {b"VP8 ", b"VP8L", b"ALPH", b"ANIM", b"ANMF"}
_VP8X_ICC, _VP8X_EXIF, _VP8X_XMP = 0x20, 0x08, 0x04


def _chunk(fourcc: bytes, body: bytes) -> bytes:
    return fourcc + struct.pack("<I", len(body)) + body + (b"\x00" if len(body) & 1 else b"")


def clean(data: bytes, opts: Options) -> Result:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise MetadataError("not a WebP")
    (riff_size,) = struct.unpack("<I", data[4:8])
    end = min(len(data), 8 + riff_size)

    chunks: List[Tuple[bytes, bytes]] = []
    pos = 12
    while pos + 8 <= end:
        fourcc = data[pos : pos + 4]
        (size,) = struct.unpack("<I", data[pos + 4 : pos + 8])
        if pos + 8 + size > end:
            raise MetadataError(f"truncated WebP chunk {fourcc!r}")
        chunks.append((fourcc, data[pos + 8 : pos + 8 + size]))
        pos += 8 + size + (size & 1)

    removed: List[Item] = []
    notes: List[str] = []
    kept: List[Tuple[bytes, bytes]] = []
    vp8x: Optional[bytearray] = None
    orientation: Optional[int] = None

    for fourcc, body in chunks:
        name = fourcc.decode("latin-1").strip()
        if fourcc == b"VP8X":
            vp8x = bytearray(body)
        elif fourcc in _KEEP:
            kept.append((fourcc, body))
        elif fourcc == b"ICCP" and opts.keep_icc:
            kept.append((fourcc, body))
        elif fourcc == b"EXIF":
            orientation = orientation or read_orientation(body)
            removed.append(Item("WebP EXIF", len(body),
                                detect.classify(None, body), detect.preview(body)))
        elif fourcc == b"XMP ":
            removed.append(Item("WebP XMP", len(body),
                                detect.classify(None, body), detect.preview(body)))
        elif fourcc == b"C2PA":
            removed.append(Item("WebP C2PA (Content Credentials)", len(body),
                                "C2PA Content Credentials", detect.preview(body)))
        else:
            removed.append(Item(f"WebP {name}", len(body),
                                detect.classify(None, body), detect.preview(body)))

    if not any(f in (b"VP8 ", b"VP8L", b"ANMF") for f, _ in kept):
        raise MetadataError("WebP has no image data")
    if end < len(data):
        tail = data[end:]
        removed.append(Item("data after RIFF", len(tail),
                            detect.classify(None, tail), detect.preview(tail)))

    out_chunks: List[bytes] = []
    exif_chunk: Optional[bytes] = None
    if vp8x is not None:
        if opts.keep_orientation and orientation:
            exif_chunk = _chunk(b"EXIF", build_orientation_exif(orientation))
            notes.append(f"kept EXIF orientation ({orientation})")
        flags = vp8x[0] & ~(_VP8X_EXIF | _VP8X_XMP | _VP8X_ICC)
        if any(f == b"ICCP" for f, _ in kept):
            flags |= _VP8X_ICC
        if exif_chunk:
            flags |= _VP8X_EXIF
        vp8x[0] = flags
        out_chunks.append(_chunk(b"VP8X", bytes(vp8x)))
    out_chunks.extend(_chunk(f, b) for f, b in kept)
    if exif_chunk:
        out_chunks.append(exif_chunk)

    payload = b"WEBP" + b"".join(out_chunks)
    return Result("WEBP", b"RIFF" + struct.pack("<I", len(payload)) + payload, removed, notes)
