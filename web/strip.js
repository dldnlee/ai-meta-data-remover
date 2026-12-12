/*
 * Browser/Node port of the Python ai_meta_remover package.
 * Lossless metadata stripping for PNG, JPEG and WebP. Image data is copied
 * byte-for-byte; only container metadata is dropped. No network access.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.AIMeta = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  class MetadataError extends Error {}

  // ---------- byte helpers ----------
  const latin1 = (u8) => {
    let s = "";
    for (let i = 0; i < u8.length; i += 0x8000) {
      s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
    }
    return s;
  };
  const ascii = (s) => Uint8Array.from(s, (c) => c.charCodeAt(0));
  const concat = (parts) => {
    let n = 0;
    for (const p of parts) n += p.length;
    const out = new Uint8Array(n);
    let o = 0;
    for (const p of parts) { out.set(p, o); o += p.length; }
    return out;
  };
  const startsWith = (u8, prefix, at = 0) => {
    if (u8.length < at + prefix.length) return false;
    for (let i = 0; i < prefix.length; i++) if (u8[at + i] !== prefix[i]) return false;
    return true;
  };
  const partition = (u8, byte) => {
    const i = u8.indexOf(byte);
    return i < 0 ? [u8, new Uint8Array(0)] : [u8.subarray(0, i), u8.subarray(i + 1)];
  };
  const u16be = (n) => Uint8Array.of((n >> 8) & 255, n & 255);
  const u32be = (n) => Uint8Array.of((n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255);
  const u32le = (n) => Uint8Array.of(n & 255, (n >>> 8) & 255, (n >>> 16) & 255, (n >>> 24) & 255);
  const view = (u8) => new DataView(u8.buffer, u8.byteOffset, u8.byteLength);

  const CRC_TABLE = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      t[n] = c >>> 0;
    }
    return t;
  })();
  const crc32 = (u8) => {
    let c = 0xffffffff;
    for (let i = 0; i < u8.length; i++) c = CRC_TABLE[(c ^ u8[i]) & 255] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };

  const MAX_INFLATE = 4 << 20;
  async function inflate(blob) {
    try {
      if (typeof DecompressionStream === "undefined") return blob;
      const ds = new DecompressionStream("deflate");
      const w = ds.writable.getWriter();
      w.write(blob).catch(() => {});
      w.close().catch(() => {});
      const reader = ds.readable.getReader();
      const chunks = [];
      let total = 0;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        chunks.push(value);
        total += value.length;
        if (total >= MAX_INFLATE) { reader.cancel().catch(() => {}); break; }
      }
      return concat(chunks).subarray(0, MAX_INFLATE);
    } catch (e) {
      return blob;
    }
  }

  // ---------- AI detection (informational labels only) ----------
  const KEYS = new Map(Object.entries({
    "parameters": "Stable Diffusion parameters (A1111/Forge)",
    "prompt": "generation prompt (ComfyUI)",
    "workflow": "ComfyUI workflow",
    "extra_pnginfo": "ComfyUI workflow",
    "sd-metadata": "InvokeAI metadata",
    "invokeai_metadata": "InvokeAI metadata",
    "invokeai_graph": "InvokeAI graph",
    "dream": "InvokeAI/Dream prompt",
    "negative_prompt": "negative prompt",
    "generation_data": "generation data",
    "fooocus_scheme": "Fooocus metadata",
    "sui_image_params": "SwarmUI parameters",
  }));
  const SIGNATURES = [
    [/negative prompt:/i, "Stable Diffusion parameters"],
    [/steps: \d+, sampler:/i, "Stable Diffusion parameters"],
    [/cfg scale:/i, "Stable Diffusion parameters"],
    [/"sampler(_name)?"\s*:/i, "generation parameters (JSON)"],
    [/comfyui|"class_type"/i, "ComfyUI"],
    [/invokeai/i, "InvokeAI"],
    [/novelai/i, "NovelAI"],
    [/fooocus/i, "Fooocus"],
    [/midjourney/i, "Midjourney"],
    [/stable[ _-]?diffusion|sdxl/i, "Stable Diffusion"],
    [/dall[-.\s]?e/i, "DALL-E"],
    [/adobe firefly|firefly/i, "Adobe Firefly"],
    [/civitai/i, "CivitAI"],
    [/leonardo\.?ai/i, "Leonardo.Ai"],
    [/c2pa|contentauth|contentcredentials/i, "C2PA Content Credentials"],
    [/trainedalgorithmicmedia/i, "IPTC 'AI generated' marker"],
    [/compositewithtrainedalgorithmicmedia/i, "IPTC 'AI composite' marker"],
    [/algorithmicmedia/i, "IPTC 'algorithmic media' marker"],
    [/synthid/i, "SynthID reference"],
  ];
  function classify(key, payload) {
    if (key) {
      const label = KEYS.get(key.trim().toLowerCase());
      if (label) return label;
    }
    const sample = latin1(payload.subarray(0, 200000));
    for (const [rx, label] of SIGNATURES) if (rx.test(sample)) return label;
    return null;
  }
  function preview(payload, limit = 100) {
    let text = new TextDecoder("utf-8").decode(payload.subarray(0, 4096));
    const bad = (text.match(/�/g) || []).length;
    if (bad > Math.floor(text.length / 8) || text.includes("\x00")) {
      const runs = latin1(payload.subarray(0, 65536)).match(/[\x20-\x7e]{6,}/g) || [];
      text = runs.slice(0, 6).join(" | ");
    }
    text = text.replace(/\s+/g, " ").trim();
    return text.length <= limit ? text : text.slice(0, limit - 1) + "…";
  }
  const item = (where, payload, ai, prev) => ({
    where,
    size: payload.length,
    ai: ai === undefined ? classify(null, payload) : ai,
    preview: prev === undefined ? preview(payload) : prev,
  });

  // ---------- EXIF orientation ----------
  const ORIENTATION = 0x0112;
  function readOrientation(exif) {
    if (startsWith(exif, ascii("Exif\x00\x00"))) exif = exif.subarray(6);
    if (exif.length < 8) return null;
    let le;
    if (exif[0] === 0x49 && exif[1] === 0x49) le = true;
    else if (exif[0] === 0x4d && exif[1] === 0x4d) le = false;
    else return null;
    const dv = view(exif);
    if (dv.getUint16(2, le) !== 42) return null;
    const ifd = dv.getUint32(4, le);
    if (ifd + 2 > exif.length) return null;
    const count = dv.getUint16(ifd, le);
    for (let k = 0; k < Math.min(count, 1024); k++) {
      const p = ifd + 2 + k * 12;
      if (p + 12 > exif.length) return null;
      const tag = dv.getUint16(p, le), typ = dv.getUint16(p + 2, le), cnt = dv.getUint32(p + 4, le);
      if (tag === ORIENTATION && typ === 3 && cnt === 1) {
        const val = dv.getUint16(p + 8, le);
        return val >= 2 && val <= 8 ? val : null;
      }
    }
    return null;
  }
  function buildOrientationExif(orientation) {
    const b = new Uint8Array(26);
    b.set(ascii("II*\x00"), 0);
    b[4] = 8; // IFD offset (LE uint32)
    b[8] = 1; // one entry
    const dv = view(b);
    dv.setUint16(10, ORIENTATION, true);
    dv.setUint16(12, 3, true);
    dv.setUint32(14, 1, true);
    dv.setUint16(18, orientation, true);
    return b;
  }

  // ---------- PNG ----------
  const PNG_SIG = Uint8Array.of(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a);
  const PNG_KEEP = new Set(["IHDR", "PLTE", "IDAT", "IEND", "tRNS", "gAMA", "cHRM", "sRGB",
    "sBIT", "bKGD", "hIST", "pHYs", "sPLT", "cICP", "mDCV", "cLLI", "acTL", "fcTL", "fdAT"]);
  const PNG_TEXT = new Set(["tEXt", "zTXt", "iTXt"]);

  function pngChunk(type, body) {
    const tb = concat([ascii(type), body]);
    return concat([u32be(body.length), tb, u32be(crc32(tb))]);
  }
  async function parsePngText(ctype, body) {
    try {
      const [key, rest] = partition(body, 0);
      let val;
      if (ctype === "tEXt") val = rest;
      else if (ctype === "zTXt") val = await inflate(rest.subarray(1));
      else {
        if (rest.length === 0) throw new Error("short iTXt");
        const compressed = rest[0];
        const [, r1] = partition(rest.subarray(2), 0); // language tag
        const [, text] = partition(r1, 0);              // translated keyword
        val = compressed ? await inflate(text) : text;
      }
      return [latin1(key), val];
    } catch (e) {
      return ["", body];
    }
  }
  async function cleanPng(data, opts) {
    if (!startsWith(data, PNG_SIG)) throw new MetadataError("not a PNG");
    const out = [PNG_SIG], removed = [], notes = [];
    let orientation = null, seenIend = false;
    let pos = PNG_SIG.length;
    const n = data.length, dv = view(data);
    while (pos + 12 <= n) {
      const length = dv.getUint32(pos);
      const ctype = latin1(data.subarray(pos + 4, pos + 8));
      const end = pos + 12 + length;
      if (end > n) throw new MetadataError("truncated PNG chunk '" + ctype + "'");
      const body = data.subarray(pos + 8, pos + 8 + length);
      const raw = data.subarray(pos, end);
      pos = end;

      if (ctype === "IEND") {
        seenIend = true;
        if (opts.keepOrientation && orientation) {
          out.push(pngChunk("eXIf", buildOrientationExif(orientation)));
          notes.push("kept EXIF orientation (" + orientation + ")");
        }
        out.push(raw);
        break;
      }
      if (PNG_KEEP.has(ctype)) out.push(raw);
      else if (ctype === "iCCP" && opts.keepIcc) out.push(raw);
      else if (PNG_TEXT.has(ctype)) {
        const [key, val] = await parsePngText(ctype, body);
        removed.push(item("PNG " + ctype + " '" + key + "'", body, classify(key, val), preview(val)));
      } else if (ctype === "eXIf") {
        orientation = readOrientation(body);
        removed.push(item("PNG eXIf (EXIF)", body));
      } else if (ctype === "caBX") {
        removed.push(item("PNG caBX (C2PA Content Credentials)", body, "C2PA Content Credentials"));
      } else {
        removed.push(item("PNG " + ctype, body));
      }
    }
    if (!seenIend) throw new MetadataError("PNG has no IEND chunk (truncated?)");
    if (pos < n) removed.push(item("data after IEND", data.subarray(pos)));
    return { format: "PNG", data: concat(out), removed, notes, reencoded: false };
  }

  // ---------- JPEG ----------
  const XMP_NS = ascii("http://ns.adobe.com/xap/1.0/\x00");
  const XMP_EXT_NS = ascii("http://ns.adobe.com/xmp/extension/\x00");

  function splitJpeg(data) {
    if (data[0] !== 0xff || data[1] !== 0xd8) throw new MetadataError("not a JPEG");
    const segs = [[0xd8, data.subarray(0, 2)]];
    const n = data.length;
    const dv = view(data);
    let i = 2;
    for (;;) {
      let j = i;
      while (j < n && data[j] === 0xff) j++;
      if (j === i || j >= n) throw new MetadataError("corrupt or truncated JPEG (no EOI marker)");
      const marker = data[j], start = j - 1;
      i = j + 1;
      if (marker === 0xd9) {
        segs.push([marker, data.subarray(start, i)]);
        return [segs, data.subarray(i)];
      }
      if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) {
        segs.push([marker, data.subarray(start, i)]);
        continue;
      }
      if (i + 2 > n) throw new MetadataError("truncated JPEG segment");
      const length = dv.getUint16(i);
      let end = i + length;
      if (length < 2 || end > n) throw new MetadataError("corrupt JPEG segment length");
      if (marker === 0xda) { // start of scan: entropy-coded data follows
        let k = end;
        for (;;) {
          k = data.indexOf(0xff, k);
          if (k === -1 || k + 1 >= n) throw new MetadataError("truncated JPEG scan data");
          const nxt = data[k + 1];
          if (nxt === 0x00 || (nxt >= 0xd0 && nxt <= 0xd7)) { k += 2; continue; }
          if (nxt === 0xff) { k += 1; continue; }
          break;
        }
        end = k;
      }
      segs.push([marker, data.subarray(start, end)]);
      i = end;
    }
  }
  const jpegSegment = (marker, payload) =>
    concat([Uint8Array.of(0xff, marker), u16be(payload.length + 2), payload]);

  async function cleanJpeg(data, opts) {
    const [segs, trailing] = splitJpeg(data);
    const kept = [], removed = [], notes = [];
    let orientation = null;
    const drop = (label, payload) => removed.push(item(label, payload));

    for (let [marker, raw] of segs) {
      const isApp = marker >= 0xe0 && marker <= 0xef;
      if (!(isApp || marker === 0xfe)) { kept.push([marker, raw]); continue; }
      let payload = raw.subarray(4);
      if (marker === 0xfe) drop("JPEG COM (comment)", payload);
      else if (marker === 0xe0) {
        if (startsWith(payload, ascii("JFIF\x00")) && payload.length >= 14) {
          if (payload[12] || payload[13]) { // embedded thumbnail
            drop("JFIF embedded thumbnail", payload.subarray(14));
            payload = concat([payload.subarray(0, 12), Uint8Array.of(0, 0)]);
            raw = jpegSegment(0xe0, payload);
          }
          kept.push([marker, raw]);
        } else drop("JPEG APP0 (non-JFIF / thumbnail extension)", payload);
      } else if (marker === 0xe1) {
        if (startsWith(payload, ascii("Exif\x00\x00"))) {
          if (orientation === null) orientation = readOrientation(payload);
          drop("JPEG APP1 (EXIF)", payload);
        } else if (startsWith(payload, XMP_NS)) drop("JPEG APP1 (XMP)", payload);
        else if (startsWith(payload, XMP_EXT_NS)) drop("JPEG APP1 (extended XMP)", payload);
        else drop("JPEG APP1 (unknown)", payload);
      } else if (marker === 0xe2) {
        const icc = startsWith(payload, ascii("ICC_PROFILE\x00"));
        if (icc && opts.keepIcc) kept.push([marker, raw]);
        else if (icc) drop("JPEG APP2 (ICC profile)", payload);
        else if (startsWith(payload, ascii("MPF\x00"))) drop("JPEG APP2 (Multi-Picture Format)", payload);
        else drop("JPEG APP2 (other)", payload);
      } else if (marker === 0xeb && payload[0] === 0x4a && payload[1] === 0x50) { // "JP"
        removed.push(item("JPEG APP11 (JUMBF / C2PA Content Credentials)", payload,
          classify(null, payload) || "C2PA Content Credentials"));
      } else if (marker === 0xed) drop("JPEG APP13 (Photoshop/IPTC)", payload);
      else if (marker === 0xee && startsWith(payload, ascii("Adobe"))) kept.push([marker, raw]);
      else drop("JPEG APP" + (marker - 0xe0), payload);
    }
    if (trailing.length) drop("data after EOI (trailer / extra images)", trailing);

    let exifSeg = null;
    if (opts.keepOrientation && orientation) {
      exifSeg = jpegSegment(0xe1, concat([ascii("Exif\x00\x00"), buildOrientationExif(orientation)]));
      notes.push("kept EXIF orientation (" + orientation + ")");
    }
    const out = [];
    for (const [marker, raw] of kept) {
      if (exifSeg && marker !== 0xd8 && marker !== 0xe0) { out.push(exifSeg); exifSeg = null; }
      out.push(raw);
    }
    return { format: "JPEG", data: concat(out), removed, notes, reencoded: false };
  }

  // ---------- WebP ----------
  const WEBP_KEEP = new Set(["VP8 ", "VP8L", "ALPH", "ANIM", "ANMF"]);
  const VP8X_ICC = 0x20, VP8X_EXIF = 0x08, VP8X_XMP = 0x04;
  const riffChunk = (fourcc, body) =>
    concat([ascii(fourcc), u32le(body.length), body, new Uint8Array(body.length & 1)]);

  async function cleanWebp(data, opts) {
    if (data.length < 12 || latin1(data.subarray(0, 4)) !== "RIFF" || latin1(data.subarray(8, 12)) !== "WEBP")
      throw new MetadataError("not a WebP");
    const dv = view(data);
    const end = Math.min(data.length, 8 + dv.getUint32(4, true));
    const chunks = [];
    let pos = 12;
    while (pos + 8 <= end) {
      const fourcc = latin1(data.subarray(pos, pos + 4));
      const size = dv.getUint32(pos + 4, true);
      if (pos + 8 + size > end) throw new MetadataError("truncated WebP chunk '" + fourcc + "'");
      chunks.push([fourcc, data.subarray(pos + 8, pos + 8 + size)]);
      pos += 8 + size + (size & 1);
    }
    const removed = [], notes = [], kept = [];
    let vp8x = null, orientation = null;
    for (const [fourcc, body] of chunks) {
      if (fourcc === "VP8X") vp8x = Uint8Array.from(body);
      else if (WEBP_KEEP.has(fourcc)) kept.push([fourcc, body]);
      else if (fourcc === "ICCP" && opts.keepIcc) kept.push([fourcc, body]);
      else if (fourcc === "EXIF") {
        orientation = orientation || readOrientation(body);
        removed.push(item("WebP EXIF", body));
      } else if (fourcc === "XMP ") removed.push(item("WebP XMP", body));
      else if (fourcc === "C2PA") removed.push(item("WebP C2PA (Content Credentials)", body, "C2PA Content Credentials"));
      else removed.push(item("WebP " + fourcc.trim(), body));
    }
    if (!kept.some(([f]) => f === "VP8 " || f === "VP8L" || f === "ANMF"))
      throw new MetadataError("WebP has no image data");
    if (end < data.length) removed.push(item("data after RIFF", data.subarray(end)));

    const outChunks = [];
    let exifChunk = null;
    if (vp8x) {
      if (opts.keepOrientation && orientation) {
        exifChunk = riffChunk("EXIF", buildOrientationExif(orientation));
        notes.push("kept EXIF orientation (" + orientation + ")");
      }
      let flags = vp8x[0] & ~(VP8X_EXIF | VP8X_XMP | VP8X_ICC);
      if (kept.some(([f]) => f === "ICCP")) flags |= VP8X_ICC;
      if (exifChunk) flags |= VP8X_EXIF;
      vp8x[0] = flags;
      outChunks.push(riffChunk("VP8X", vp8x));
    }
    for (const [f, b] of kept) outChunks.push(riffChunk(f, b));
    if (exifChunk) outChunks.push(exifChunk);
    const payload = concat([ascii("WEBP"), ...outChunks]);
    return {
      format: "WEBP",
      data: concat([ascii("RIFF"), u32le(payload.length), payload]),
      removed, notes, reencoded: false,
    };
  }

  // ---------- dispatch ----------
  function sniffFormat(d) {
    if (startsWith(d, PNG_SIG)) return "PNG";
    if (d[0] === 0xff && d[1] === 0xd8) return "JPEG";
    if (d.length >= 12 && latin1(d.subarray(0, 4)) === "RIFF" && latin1(d.subarray(8, 12)) === "WEBP") return "WEBP";
    const h6 = latin1(d.subarray(0, 6));
    if (h6 === "GIF87a" || h6 === "GIF89a") return "GIF";
    if (h6.startsWith("BM")) return "BMP";
    const h4 = latin1(d.subarray(0, 4));
    if (h4 === "II*\x00" || h4 === "MM\x00*") return "TIFF";
    return null;
  }

  async function cleanBytes(data, options) {
    const opts = Object.assign({ keepIcc: true, keepOrientation: true }, options);
    const fmt = sniffFormat(data);
    if (fmt === "PNG") return cleanPng(data, opts);
    if (fmt === "JPEG") return cleanJpeg(data, opts);
    if (fmt === "WEBP") return cleanWebp(data, opts);
    if (fmt) throw new MetadataError(fmt + " isn't supported in the browser version. The command-line tool handles it.");
    throw new MetadataError("unsupported or unrecognised image format");
  }

  // ---------- helpers for the UI ----------
  /** Insert tEXt chunks before IEND (used to build the clearly-labelled sample image). */
  function injectPngText(png, entries) {
    const iend = png.length - 12;
    if (!startsWith(png, PNG_SIG) || latin1(png.subarray(iend + 4, iend + 8)) !== "IEND")
      throw new MetadataError("not a PNG ending in IEND");
    const enc = new TextEncoder();
    const chunks = entries.map(([k, v]) => pngChunk("tEXt", concat([ascii(k), Uint8Array.of(0), enc.encode(v)])));
    return concat([png.subarray(0, iend), ...chunks, png.subarray(iend)]);
  }

  /** Store-only ZIP archive. files: [{name, data: Uint8Array}] */
  function buildZip(files, now = new Date()) {
    const enc = new TextEncoder();
    const time = (now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1);
    const date = ((now.getFullYear() - 1980) << 9) | ((now.getMonth() + 1) << 5) | now.getDate();
    const le16 = (n) => Uint8Array.of(n & 255, (n >>> 8) & 255);
    const local = [], central = [];
    let offset = 0;
    for (const f of files) {
      const name = enc.encode(f.name), crc = crc32(f.data), size = f.data.length;
      const common = [le16(20), le16(0x0800), le16(0), le16(time), le16(date), u32le(crc), u32le(size), u32le(size), le16(name.length), le16(0)];
      const head = concat([u32le(0x04034b50), ...common, name]);
      local.push(head, f.data);
      central.push(concat([
        u32le(0x02014b50), le16(20), ...common, le16(0), le16(0), le16(0), u32le(0), u32le(offset), name,
      ]));
      offset += head.length + size;
    }
    const cd = concat(central);
    const end = concat([u32le(0x06054b50), le16(0), le16(0), le16(files.length), le16(files.length),
      u32le(cd.length), u32le(offset), le16(0)]);
    return concat([...local, cd, end]);
  }

  return { MetadataError, cleanBytes, sniffFormat, classify, preview, crc32, injectPngText, buildZip,
    readOrientation, buildOrientationExif };
});
