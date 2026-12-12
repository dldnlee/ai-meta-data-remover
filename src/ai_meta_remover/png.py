"""Lossless PNG metadata stripping (chunk-level; IDAT is never touched)."""

from __future__ import annotations

import struct
import zlib
from typing import List, Optional, Tuple

from . import detect
from .core import Item, MetadataError, Options, Result
from .exif import build_orientation_exif, read_orientation

SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Chunks needed to decode or correctly render the image. Everything else
# (text, time, EXIF, C2PA "caBX", private chunks, ...) is dropped.
_KEEP = {
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB",
    b"sBIT", b"bKGD", b"hIST", b"pHYs", b"sPLT", b"cICP", b"mDCV", b"cLLI",
    b"acTL", b"fcTL", b"fdAT",
}
_ICC = b"iCCP"
_TEXT = (b"tEXt", b"zTXt", b"iTXt")
_MAX_INFLATE = 4 << 20


def _inflate(blob: bytes) -> bytes:
    try:
        return zlib.decompressobj().decompress(blob, _MAX_INFLATE)
    except zlib.error:
        return blob


def _parse_text(ctype: bytes, body: bytes) -> Tuple[str, bytes]:
    """Return (keyword, text bytes) for a text chunk; best effort."""
    try:
        key, _, rest = body.partition(b"\x00")
        if ctype == b"tEXt":
            val = rest
        elif ctype == b"zTXt":
            val = _inflate(rest[1:])
        else:  # iTXt
            compressed = rest[0]
            _lang, _, rest = rest[2:].partition(b"\x00")
            _translated, _, text = rest.partition(b"\x00")
            val = _inflate(text) if compressed else text
        return key.decode("latin-1"), val
    except Exception:
        return "", body


def _chunk(ctype: bytes, body: bytes) -> bytes:
    crc = zlib.crc32(ctype + body) & 0xFFFFFFFF
    return struct.pack(">I", len(body)) + ctype + body + struct.pack(">I", crc)


def clean(data: bytes, opts: Options) -> Result:
    if not data.startswith(SIGNATURE):
        raise MetadataError("not a PNG")

    out: List[bytes] = [SIGNATURE]
    removed: List[Item] = []
    notes: List[str] = []
    orientation: Optional[int] = None
    pos, n = len(SIGNATURE), len(data)
    seen_iend = False

    while pos + 12 <= n:
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        ctype = data[pos + 4 : pos + 8]
        end = pos + 12 + length
        if end > n:
            raise MetadataError(f"truncated PNG chunk {ctype!r}")
        body = data[pos + 8 : pos + 8 + length]
        raw = data[pos:end]
        pos = end
        name = ctype.decode("latin-1")

        if ctype == b"IEND":
            seen_iend = True
            if opts.keep_orientation and orientation:
                out.append(_chunk(b"eXIf", build_orientation_exif(orientation)))
                notes.append(f"kept EXIF orientation ({orientation})")
            out.append(raw)
            break
        if ctype in _KEEP:
            out.append(raw)
        elif ctype == _ICC and opts.keep_icc:
            out.append(raw)
        elif ctype in _TEXT:
            key, val = _parse_text(ctype, body)
            removed.append(Item(f"PNG {name} '{key}'", length,
                                detect.classify(key, val), detect.preview(val)))
        elif ctype == b"eXIf":
            orientation = read_orientation(body)
            removed.append(Item("PNG eXIf (EXIF)", length,
                                detect.classify(None, body), detect.preview(body)))
        elif ctype == b"caBX":
            removed.append(Item("PNG caBX (C2PA Content Credentials)", length,
                                "C2PA Content Credentials", detect.preview(body)))
        else:
            removed.append(Item(f"PNG {name}", length,
                                detect.classify(None, body), detect.preview(body)))

    if not seen_iend:
        raise MetadataError("PNG has no IEND chunk (truncated?)")
    if pos < n:
        tail = data[pos:]
        removed.append(Item("data after IEND", len(tail),
                            detect.classify(None, tail), detect.preview(tail)))
    return Result("PNG", b"".join(out), removed, notes)
