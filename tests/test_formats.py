import io
import struct
import zlib

import pytest
from PIL import Image

from ai_meta_remover import MetadataError, Options, clean_bytes
from ai_meta_remover import jpeg, png, webp
from ai_meta_remover.exif import read_orientation

from conftest import A1111, exif_with, make_pixels, same_pixels

LEAKS = [b"Negative prompt", b"KSampler", b"NovelAI", b"midjourney", b"trainedAlgorithmicMedia",
         b"Stable Diffusion", b"ComfyUI", b"Steps: 20", "über prompt".encode()]


def assert_no_leaks(data: bytes):
    for needle in LEAKS:
        assert needle not in data, needle


# ---------- PNG ----------

def test_png_strips_everything_and_keeps_pixels(png_ai):
    res = clean_bytes(png_ai)
    assert_no_leaks(res.data)
    assert same_pixels(png_ai, res.data)
    assert not res.reencoded
    assert res.ai_count >= 3
    keys = " ".join(i.where for i in res.removed)
    assert "'parameters'" in keys and "'workflow'" in keys and "eXIf" in keys


def test_png_idat_is_byte_identical(png_ai):
    def idat(b):
        out, pos = b"", 8
        while pos < len(b):
            (n,) = struct.unpack(">I", b[pos:pos + 4])
            if b[pos + 4:pos + 8] == b"IDAT":
                out += b[pos + 8:pos + 8 + n]
            pos += 12 + n
        return out
    assert idat(png_ai) == idat(clean_bytes(png_ai).data)


def test_png_keeps_rendering_chunks(png_ai):
    out = clean_bytes(png_ai).data
    assert b"pHYs" in out and b"IHDR" in out and b"IEND" in out


def test_png_c2pa_chunk_and_trailing(png_ai):
    # inject a caBX chunk before IEND and junk after it
    iend = png_ai.rindex(b"IEND") - 4
    body = b"\x00\x00\x00\x20jumbc2pa" + b"x" * 40
    cabx = struct.pack(">I", len(body)) + b"caBX" + body + struct.pack(
        ">I", zlib.crc32(b"caBX" + body) & 0xFFFFFFFF)
    data = png_ai[:iend] + cabx + png_ai[iend:] + b"TRAILING-SECRET"
    res = clean_bytes(data)
    assert b"caBX" not in res.data and b"TRAILING-SECRET" not in res.data
    assert any("C2PA" in (i.ai or "") for i in res.removed)
    assert same_pixels(png_ai, res.data)


def test_png_idempotent(png_ai):
    once = clean_bytes(png_ai).data
    again = clean_bytes(once)
    assert again.removed == [] and again.data == once


def test_png_orientation_kept_as_minimal_exif():
    buf = io.BytesIO()
    make_pixels().save(buf, "PNG", exif=exif_with(orientation=6, software="ComfyUI"))
    res = clean_bytes(buf.getvalue())
    assert b"ComfyUI" not in res.data
    assert Image.open(io.BytesIO(res.data)).getexif().get(0x0112) == 6
    res2 = clean_bytes(buf.getvalue(), Options(keep_orientation=False))
    assert 0x0112 not in Image.open(io.BytesIO(res2.data)).getexif()


def test_png_icc_option():
    buf = io.BytesIO()
    from PIL import ImageCms
    prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    make_pixels().save(buf, "PNG", icc_profile=prof)
    assert b"iCCP" in clean_bytes(buf.getvalue()).data
    assert b"iCCP" not in clean_bytes(buf.getvalue(), Options(keep_icc=False)).data


def test_png_truncated_rejected(png_ai):
    with pytest.raises(MetadataError):
        clean_bytes(png_ai[:-20])


# ---------- JPEG ----------

def test_jpeg_strips_everything_and_decodes_identically(jpeg_ai):
    assert any(n in jpeg_ai for n in (b"midjourney", b"Negative prompt"))
    res = clean_bytes(jpeg_ai)
    assert_no_leaks(res.data)
    assert same_pixels(jpeg_ai, res.data)
    assert not res.reencoded
    assert res.ai_count >= 3
    assert len(res.data) < len(jpeg_ai)
    assert b"Exif" not in res.data and b"xap" not in res.data


def test_jpeg_scan_data_byte_identical(jpeg_ai):
    def scan(b):
        return b[b.index(b"\xff\xda"):]
    assert scan(jpeg_ai) == scan(clean_bytes(jpeg_ai).data)


def test_jpeg_orientation_preserved_minimal():
    buf = io.BytesIO()
    make_pixels().save(buf, "JPEG", exif=exif_with(orientation=6, comment=A1111))
    res = clean_bytes(buf.getvalue())
    assert b"Negative prompt" not in res.data
    assert read_orientation(Image.open(io.BytesIO(res.data)).info["exif"]) == 6
    assert len(Image.open(io.BytesIO(res.data)).info["exif"]) < 40
    res2 = clean_bytes(buf.getvalue(), Options(keep_orientation=False))
    assert "exif" not in Image.open(io.BytesIO(res2.data)).info


def test_jpeg_app11_c2pa_and_trailer(jpeg_ai):
    payload = b"JP\x00\x01\x00\x00\x00\x00jumb\x00\x00\x00\x1ejumdc2pa" + b"y" * 30
    seg = b"\xff\xeb" + struct.pack(">H", len(payload) + 2) + payload
    data = jpeg_ai[:2] + seg + jpeg_ai[2:] + b"APPENDED-SECRET"
    res = clean_bytes(data)
    assert b"c2pa" not in res.data and b"APPENDED-SECRET" not in res.data
    assert any(i.ai == "C2PA Content Credentials" for i in res.removed)
    assert same_pixels(jpeg_ai, res.data)


def test_jpeg_jfif_thumbnail_scrubbed():
    thumb = b"\x01\x02\x03" * 4  # 2x2 RGB
    jfif = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x02\x02" + thumb
    buf = io.BytesIO()
    make_pixels().save(buf, "JPEG")
    raw = buf.getvalue()
    j = raw.index(b"\xff\xe0")
    (n,) = struct.unpack(">H", raw[j + 2:j + 4])
    data = raw[:j] + b"\xff\xe0" + struct.pack(">H", len(jfif) + 2) + jfif + raw[j + 2 + n:]
    out = clean_bytes(data).data
    assert thumb not in out and same_pixels(raw, out)
    assert Image.open(io.BytesIO(out)).info["jfif"] == 0x0101


def test_jpeg_progressive_and_restart_markers():
    buf = io.BytesIO()
    make_pixels((200, 160)).save(buf, "JPEG", progressive=True, quality=80,
                                 exif=exif_with(comment=A1111))
    res = clean_bytes(buf.getvalue())
    assert same_pixels(buf.getvalue(), res.data)
    assert b"Negative prompt" not in res.data


def test_jpeg_truncated_rejected(jpeg_ai):
    with pytest.raises(MetadataError):
        clean_bytes(jpeg_ai[:-30])


# ---------- WebP ----------

def test_webp_lossless_strips_and_keeps_pixels(webp_ai):
    assert b"Negative prompt" in webp_ai
    res = clean_bytes(webp_ai)
    assert_no_leaks(res.data)
    assert same_pixels(webp_ai, res.data)
    assert res.ai_count >= 2 and not res.reencoded
    im = Image.open(io.BytesIO(res.data))
    assert "exif" not in im.info and "xmp" not in im.info


def test_webp_riff_size_consistent(webp_ai):
    out = clean_bytes(webp_ai).data
    assert struct.unpack("<I", out[4:8])[0] == len(out) - 8


def test_webp_lossy_and_orientation():
    buf = io.BytesIO()
    make_pixels().save(buf, "WEBP", quality=80, exif=exif_with(orientation=3, comment=A1111))
    res = clean_bytes(buf.getvalue())
    assert b"Negative prompt" not in res.data
    assert same_pixels(buf.getvalue(), res.data)
    assert Image.open(io.BytesIO(res.data)).getexif().get(0x0112) == 3


def test_webp_animated_preserved():
    frames = [make_pixels().rotate(a) for a in (0, 90, 180)]
    buf = io.BytesIO()
    frames[0].save(buf, "WEBP", save_all=True, append_images=frames[1:], duration=50,
                   lossless=True, exif=exif_with(comment=A1111))
    res = clean_bytes(buf.getvalue())
    out = Image.open(io.BytesIO(res.data))
    assert out.n_frames == 3 and b"Negative prompt" not in res.data


# ---------- fallback formats ----------

@pytest.mark.parametrize("fmt", ["GIF", "BMP", "TIFF"])
def test_fallback_formats(fmt):
    buf = io.BytesIO()
    kw = {"description": "prompt: secret"} if fmt == "TIFF" else {}
    make_pixels().save(buf, fmt, **kw)
    res = clean_bytes(buf.getvalue())
    assert res.reencoded
    assert b"secret" not in res.data
    assert same_pixels(buf.getvalue(), res.data) or fmt == "GIF"


def test_unsupported_and_garbage():
    with pytest.raises(MetadataError):
        clean_bytes(b"not an image at all")
