import io
import struct

import pytest
from PIL import Image, ImageChops
from PIL.PngImagePlugin import PngInfo

A1111 = (
    "a castle on a hill, masterpiece\n"
    "Negative prompt: blurry, lowres\n"
    "Steps: 20, Sampler: Euler a, CFG scale: 7, Seed: 123, Size: 64x48, Model: sdxl"
)
WORKFLOW = '{"1": {"class_type": "KSampler", "inputs": {"seed": 1}}}'


def make_pixels(size=(64, 48)):
    im = Image.new("RGB", size)
    im.putdata([(x * 4 % 256, y * 5 % 256, (x * y) % 256)
                for y in range(size[1]) for x in range(size[0])])
    return im


def same_pixels(a: bytes, b: bytes) -> bool:
    ia, ib = Image.open(io.BytesIO(a)), Image.open(io.BytesIO(b))
    ia.load(); ib.load()
    return ia.mode == ib.mode and ia.size == ib.size and ImageChops.difference(
        ia.convert("RGBA"), ib.convert("RGBA")).getbbox() is None


def exif_with(orientation=None, comment=None, software=None) -> bytes:
    ex = Image.Exif()
    if orientation:
        ex[0x0112] = orientation
    if software:
        ex[0x0131] = software
    if comment:
        ex.get_ifd(0x8769)[0x9286] = b"ASCII\x00\x00\x00" + comment.encode()
    return ex.tobytes()


def xmp_packet(extra="") -> bytes:
    return (b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
            b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            b'<rdf:Description xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/" '
            b'Iptc4xmpExt:DigitalSourceType="http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia">'
            + extra.encode() + b'</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>')


@pytest.fixture
def png_ai() -> bytes:
    info = PngInfo()
    info.add_text("parameters", A1111)
    info.add_text("prompt", WORKFLOW)
    info.add_text("workflow", "{}", zip=True)
    info.add_itxt("Description", "über prompt", lang="en", tkey="Description")
    info.add_text("Software", "NovelAI")
    buf = io.BytesIO()
    make_pixels().save(buf, "PNG", pnginfo=info, exif=exif_with(software="ComfyUI"),
                       dpi=(72, 72))
    return buf.getvalue()


@pytest.fixture
def jpeg_ai() -> bytes:
    buf = io.BytesIO()
    xmp = b"http://ns.adobe.com/xap/1.0/\x00" + xmp_packet()
    im = make_pixels()
    im.save(buf, "JPEG", quality=90, exif=exif_with(comment=A1111, software="Stable Diffusion"),
            comment=b"made with midjourney", xmp=xmp[len(b"http://ns.adobe.com/xap/1.0/\x00"):])
    return buf.getvalue()


@pytest.fixture
def webp_ai() -> bytes:
    buf = io.BytesIO()
    make_pixels().save(buf, "WEBP", lossless=True, exif=exif_with(comment=A1111),
                       xmp=xmp_packet())
    return buf.getvalue()
