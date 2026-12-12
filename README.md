# ai-meta-remover

Strip AI-generation metadata from images — prompts, ComfyUI/A1111/InvokeAI/NovelAI
parameters, C2PA Content Credentials, IPTC "AI generated" tags, EXIF, XMP, comments.

PNG, JPEG and WebP are cleaned **losslessly at the container level**: image data
(`IDAT`, JPEG scan data, WebP bitstream) is copied byte-for-byte, never re-encoded.
GIF, BMP and single-frame TIFF are re-encoded from decoded pixels.

## Install

```bash
pip install .            # or: pip install -e ".[test]"
```

Requires Python 3.9+ and Pillow.

## Browser version

`web/index.html` is a drag-and-drop version of the same tool. Open it in any
modern browser (double-click it, or serve the `web/` folder statically). It runs
entirely client-side: no uploads, no network requests, works offline.

- Drop files or whole folders, or click to choose; see what was removed per file
  (AI-related items flagged); download each file or everything as a `.zip`.
- PNG, JPEG and WebP only. GIF/BMP/TIFF need the command-line tool.
- `web/strip.js` is a line-for-line port of the Python stripper. The test suite
  checks that it produces byte-identical output to the Python version.

## Usage

```bash
ai-meta-remover image.png                 # writes image.clean.png, original untouched
ai-meta-remover -n *.png *.jpg            # inspect only: list metadata, AI-related items flagged
ai-meta-remover -r -o cleaned/ photos/    # whole folder tree into cleaned/, same structure
ai-meta-remover -i image.webp             # overwrite in place (atomic)
```

| Option | Effect |
| --- | --- |
| `-n`, `--dry-run`, `--inspect` | Show what is there, write nothing |
| `-o DIR` | Write cleaned copies to `DIR` with original names |
| `-i`, `--in-place` | Overwrite originals |
| `-r` | Recurse into directories |
| `-f` | Overwrite existing output files |
| `--suffix S` | Default output suffix (`.clean`) |
| `--strip-icc` | Also drop the ICC colour profile (kept by default — it affects colours) |
| `--no-keep-orientation` | Also drop EXIF orientation (kept by default so photos don't turn sideways) |
| `-v` / `-q` | List every removed item / print errors only |

Also runnable as `python -m ai_meta_remover`. Exit code is `1` if any file failed.

## What is removed

| Format | Removed | Kept |
| --- | --- | --- |
| PNG | `tEXt`/`zTXt`/`iTXt`, `eXIf`, `tIME`, C2PA `caBX`, unknown chunks, data after `IEND` | pixel + colour chunks (`IHDR`, `IDAT`, `PLTE`, `tRNS`, `gAMA`, `sRGB`, `iCCP`, `pHYs`, APNG…) |
| JPEG | EXIF, XMP (incl. extended), APP11 JUMBF/C2PA, IPTC/Photoshop, comments, MPF, JFIF thumbnail, data after EOI | JFIF header, ICC profile, Adobe colour flag, quantisation/Huffman tables, scan data |
| WebP | `EXIF`, `XMP `, `C2PA`, unknown chunks | `VP8`/`VP8L`/`ALPH`/`ANIM`/`ANMF`, ICC profile (`VP8X` flags rewritten) |

Orientation is preserved as a tiny orientation-only EXIF block.

## Limits — please read

- **Metadata only.** Invisible pixel-domain watermarks (e.g. Google SynthID, Stable
  Signature) are part of the image and are *not* removed. Neither is anything a
  viewer could infer from the content itself.
- Dropping C2PA/IPTC AI labels removes provenance information. That is fine for
  privacy (hiding your prompts and workflows), but don't use it to present AI
  images as human-made where disclosure is required.
- Animated GIF/TIFF and formats such as HEIC/AVIF are rejected, not mangled.

## Development

```bash
pip install -e ".[test]" && pytest
```

The browser/Python parity tests need `node` and are skipped without it.
