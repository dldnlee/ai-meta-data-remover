"""Minimal EXIF helpers: read orientation, build an orientation-only block."""

from __future__ import annotations

import struct
from typing import Optional

_ORIENTATION = 0x0112


def read_orientation(exif: bytes) -> Optional[int]:
    """Return EXIF orientation (2..8) or None when absent/normal/unparseable."""
    if exif.startswith(b"Exif\x00\x00"):
        exif = exif[6:]
    if len(exif) < 8:
        return None
    if exif[:2] == b"II":
        e = "<"
    elif exif[:2] == b"MM":
        e = ">"
    else:
        return None
    try:
        if struct.unpack(e + "H", exif[2:4])[0] != 42:
            return None
        ifd = struct.unpack(e + "I", exif[4:8])[0]
        (count,) = struct.unpack(e + "H", exif[ifd : ifd + 2])
        for k in range(min(count, 1024)):
            p = ifd + 2 + k * 12
            if p + 12 > len(exif):
                return None
            tag, typ, cnt = struct.unpack(e + "HHI", exif[p : p + 8])
            if tag == _ORIENTATION and typ == 3 and cnt == 1:
                (val,) = struct.unpack(e + "H", exif[p + 8 : p + 10])
                return val if 2 <= val <= 8 else None
    except struct.error:
        return None
    return None


def build_orientation_exif(orientation: int) -> bytes:
    """Raw TIFF-structured EXIF containing only the orientation tag."""
    header = b"II*\x00" + struct.pack("<I", 8)
    entry = struct.pack("<HHIHH", _ORIENTATION, 3, 1, orientation, 0)
    return header + struct.pack("<H", 1) + entry + struct.pack("<I", 0)
