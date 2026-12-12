"""The browser port (web/strip.js) must match the Python implementation byte-for-byte."""
import io
import json
import shutil
import struct
import subprocess
import zipfile
import zlib
from pathlib import Path

import pytest
from PIL import Image, ImageCms

from ai_meta_remover import Options, clean_bytes
from conftest import A1111, exif_with, make_pixels, xmp_packet

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "web" / "test" / "run.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def run_js(tmp_path, data, *flags):
    src, dst = tmp_path / "in.bin", tmp_path / "out.bin"
    src.write_bytes(data)
    proc = subprocess.run(["node", str(RUN), str(src), str(dst), *flags],
                          capture_output=True, text=True, check=True)
    info = json.loads(proc.stdout)
    return info, (dst.read_bytes() if info["ok"] else None)


def png_with_cabx(png_ai):
    iend = png_ai.rindex(b"IEND") - 4
    body = b"\x00\x00\x00\x20jumbc2pa" + b"x" * 40
    cabx = struct.pack(">I", len(body)) + b"caBX" + body + struct.pack(
        ">I", zlib.crc32(b"caBX" + body) & 0xFFFFFFFF)
    return png_ai[:iend] + cabx + png_ai[iend:] + b"TRAILING-SECRET"


def jpeg_with_app11(jpeg_ai):
    payload = b"JP\x00\x01\x00\x00\x00\x00jumb\x00\x00\x00\x1ejumdc2pa" + b"y" * 30
    seg = b"\xff\xeb" + struct.pack(">H", len(payload) + 2) + payload
    return jpeg_ai[:2] + seg + jpeg_ai[2:] + b"APPENDED-SECRET"


def jpeg_with_thumb():
    thumb = b"\x01\x02\x03" * 4
    jfif = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x02\x02" + thumb
    buf = io.BytesIO()
    make_pixels().save(buf, "JPEG")
    raw = buf.getvalue()
    j = raw.index(b"\xff\xe0")
    (n,) = struct.unpack(">H", raw[j + 2:j + 4])
    return raw[:j] + b"\xff\xe0" + struct.pack(">H", len(jfif) + 2) + jfif + raw[j + 2 + n:]


def save(fmt, **kw):
    buf = io.BytesIO()
    make_pixels().save(buf, fmt, **kw)
    return buf.getvalue()


def cases(png_ai, jpeg_ai, webp_ai):
    prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    frames = [make_pixels().rotate(a) for a in (0, 90, 180)]
    anim = io.BytesIO()
    frames[0].save(anim, "WEBP", save_all=True, append_images=frames[1:], duration=50,
                   lossless=True, exif=exif_with(comment=A1111))
    return {
        "png_ai": png_ai,
        "png_cabx_trailing": png_with_cabx(png_ai),
        "png_orient": save("PNG", exif=exif_with(orientation=6, software="ComfyUI")),
        "png_icc": save("PNG", icc_profile=prof),
        "jpeg_ai": jpeg_ai,
        "jpeg_app11_trailer": jpeg_with_app11(jpeg_ai),
        "jpeg_thumb": jpeg_with_thumb(),
        "jpeg_orient": save("JPEG", exif=exif_with(orientation=6, comment=A1111)),
        "jpeg_progressive": save("JPEG", progressive=True, quality=80, exif=exif_with(comment=A1111)),
        "jpeg_icc": save("JPEG", icc_profile=prof, comment=b"hello"),
        "webp_ai": webp_ai,
        "webp_lossy_orient": save("WEBP", quality=80, exif=exif_with(orientation=3, comment=A1111)),
        "webp_anim": anim.getvalue(),
        "webp_icc": save("WEBP", lossless=True, icc_profile=prof, xmp=xmp_packet()),
    }


@pytest.mark.parametrize("flags,opts", [
    ((), Options()),
    (("--strip-icc",), Options(keep_icc=False)),
    (("--no-keep-orientation",), Options(keep_orientation=False)),
])
def test_js_matches_python(tmp_path, png_ai, jpeg_ai, webp_ai, flags, opts):
    for name, data in cases(png_ai, jpeg_ai, webp_ai).items():
        py = clean_bytes(data, opts)
        info, js_out = run_js(tmp_path, data, *flags)
        assert info["ok"], (name, info)
        assert js_out == py.data, f"{name}: output differs"
        assert [(i["where"], i["size"], i["ai"]) for i in info["removed"]] == \
               [(i.where, i.size, i.ai) for i in py.removed], f"{name}: report differs"
        assert info["notes"] == py.notes, name


def test_js_rejects_like_python(tmp_path, png_ai, jpeg_ai, webp_ai):
    for data in (png_ai[:-20], jpeg_ai[:-30], webp_ai[:-10], b"not an image"):
        info, _ = run_js(tmp_path, data)
        assert not info["ok"] and info["isMetadataError"]


def test_js_gif_points_to_cli(tmp_path):
    info, _ = run_js(tmp_path, save("GIF"))
    assert not info["ok"] and "command-line" in info["error"]


def test_js_zip_is_valid(tmp_path):
    out = tmp_path / "z.zip"
    script = (
        "const A=require(process.argv[1]);const fs=require('fs');"
        "const z=A.buildZip([{name:'a.clean.png',data:new Uint8Array([1,2,3,4])},"
        "{name:'dir ü/b.jpg',data:new Uint8Array(70000).fill(7)}]);"
        "fs.writeFileSync(process.argv[2],z);"
    )
    subprocess.run(["node", "-e", script, str(ROOT / "web" / "strip.js"), str(out)], check=True)
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        assert z.namelist() == ["a.clean.png", "dir ü/b.jpg"]
        assert z.read("a.clean.png") == bytes([1, 2, 3, 4])
        assert z.read("dir ü/b.jpg") == bytes([7]) * 70000


def test_js_inject_png_text_roundtrip(tmp_path):
    out = tmp_path / "s.png"
    buf = io.BytesIO()
    make_pixels().save(buf, "PNG")
    (tmp_path / "in.png").write_bytes(buf.getvalue())
    script = (
        "const A=require(process.argv[1]);const fs=require('fs');"
        "const b=new Uint8Array(fs.readFileSync(process.argv[2]));"
        "fs.writeFileSync(process.argv[3],A.injectPngText(b,[['parameters','hello\\nNegative prompt: x']]));"
    )
    subprocess.run(["node", "-e", script, str(ROOT / "web" / "strip.js"), str(tmp_path / "in.png"), str(out)], check=True)
    im = Image.open(out)
    im.load()
    assert im.text["parameters"].startswith("hello")
