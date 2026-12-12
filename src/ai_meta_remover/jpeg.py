"""Lossless JPEG metadata stripping (segment-level; scan data is never touched)."""

from __future__ import annotations

import struct
from typing import List, Optional, Tuple

from . import detect
from .core import Item, MetadataError, Options, Result
from .exif import build_orientation_exif, read_orientation

_XMP = b"http://ns.adobe.com/xap/1.0/\x00"
_XMP_EXT = b"http://ns.adobe.com/xmp/extension/\x00"


def _split(data: bytes) -> Tuple[List[Tuple[int, bytes]], bytes]:
    """Split into (marker, raw bytes) segments and any data after EOI."""
    if data[:2] != b"\xff\xd8":
        raise MetadataError("not a JPEG")
    segs: List[Tuple[int, bytes]] = [(0xD8, data[:2])]
    n, i = len(data), 2
    while True:
        j = i
        while j < n and data[j] == 0xFF:
            j += 1
        if j == i or j >= n:
            raise MetadataError("corrupt or truncated JPEG (no EOI marker)")
        marker, start, i = data[j], j - 1, j + 1
        if marker == 0xD9:
            segs.append((marker, data[start:i]))
            return segs, data[i:]
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            segs.append((marker, data[start:i]))
            continue
        if i + 2 > n:
            raise MetadataError("truncated JPEG segment")
        (length,) = struct.unpack(">H", data[i : i + 2])
        end = i + length
        if length < 2 or end > n:
            raise MetadataError("corrupt JPEG segment length")
        if marker == 0xDA:  # start of scan: entropy-coded data follows
            k = end
            while True:
                k = data.find(b"\xff", k)
                if k == -1 or k + 1 >= n:
                    raise MetadataError("truncated JPEG scan data")
                nxt = data[k + 1]
                if nxt == 0x00 or 0xD0 <= nxt <= 0xD7 or nxt == 0xFF:
                    k += 2 if nxt != 0xFF else 1
                    continue
                break
            end = k
        segs.append((marker, data[start:end]))
        i = end


def _segment(marker: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def clean(data: bytes, opts: Options) -> Result:
    segs, trailing = _split(data)
    kept: List[Tuple[int, bytes]] = []
    removed: List[Item] = []
    notes: List[str] = []
    orientation: Optional[int] = None

    def drop(label: str, payload: bytes, key: Optional[str] = None) -> None:
        removed.append(Item(label, len(payload), detect.classify(key, payload),
                            detect.preview(payload)))

    for marker, raw in segs:
        is_app = 0xE0 <= marker <= 0xEF
        if not (is_app or marker == 0xFE):
            kept.append((marker, raw))
            continue
        payload = raw[4:]
        if marker == 0xFE:
            drop("JPEG COM (comment)", payload)
        elif marker == 0xE0:
            if payload.startswith(b"JFIF\x00") and len(payload) >= 14:
                if payload[12] or payload[13]:  # embedded thumbnail
                    drop("JFIF embedded thumbnail", payload[14:])
                    payload = payload[:12] + b"\x00\x00"
                    raw = _segment(0xE0, payload)
                kept.append((marker, raw))
            else:
                drop("JPEG APP0 (non-JFIF / thumbnail extension)", payload)
        elif marker == 0xE1:
            if payload.startswith(b"Exif\x00\x00"):
                if orientation is None:
                    orientation = read_orientation(payload)
                drop("JPEG APP1 (EXIF)", payload)
            elif payload.startswith(_XMP):
                drop("JPEG APP1 (XMP)", payload)
            elif payload.startswith(_XMP_EXT):
                drop("JPEG APP1 (extended XMP)", payload)
            else:
                drop("JPEG APP1 (unknown)", payload)
        elif marker == 0xE2:
            if payload.startswith(b"ICC_PROFILE\x00") and opts.keep_icc:
                kept.append((marker, raw))
            elif payload.startswith(b"ICC_PROFILE\x00"):
                drop("JPEG APP2 (ICC profile)", payload)
            elif payload.startswith(b"MPF\x00"):
                drop("JPEG APP2 (Multi-Picture Format)", payload)
            else:
                drop("JPEG APP2 (other)", payload)
        elif marker == 0xEB and payload[:2] == b"JP":
            removed.append(Item("JPEG APP11 (JUMBF / C2PA Content Credentials)",
                                len(payload), detect.classify(None, payload)
                                or "C2PA Content Credentials", detect.preview(payload)))
        elif marker == 0xED:
            drop("JPEG APP13 (Photoshop/IPTC)", payload)
        elif marker == 0xEE and payload.startswith(b"Adobe"):
            kept.append((marker, raw))  # colour-transform flag, needed to decode
        else:
            drop(f"JPEG APP{marker - 0xE0}", payload)

    if trailing:
        drop("data after EOI (trailer / extra images)", trailing)

    # Assemble. A minimal orientation-only EXIF goes after any leading JFIF APP0.
    exif_seg: Optional[bytes] = None
    if opts.keep_orientation and orientation:
        exif_seg = _segment(0xE1, b"Exif\x00\x00" + build_orientation_exif(orientation))
        notes.append(f"kept EXIF orientation ({orientation})")
    out: List[bytes] = []
    for marker, raw in kept:
        if exif_seg and marker not in (0xD8, 0xE0):
            out.append(exif_seg)
            exif_seg = None
        out.append(raw)
    return Result("JPEG", b"".join(out), removed, notes)
