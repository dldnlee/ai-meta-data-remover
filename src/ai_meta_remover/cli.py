"""Command-line interface."""

from __future__ import annotations

import argparse
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

from . import __version__
from .core import MetadataError, Options, Result, clean_bytes

EXTENSIONS = {".png", ".jpg", ".jpeg", ".jpe", ".jfif", ".webp", ".gif", ".bmp", ".tif", ".tiff"}

WATERMARK_NOTE = (
    "Note: this removes file metadata only. Invisible pixel-level watermarks "
    "(e.g. SynthID) are not metadata and are not affected."
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ai-meta-remover",
        description="Remove AI-generation metadata (prompts, workflows, C2PA, EXIF, XMP, "
        "text chunks) from images. PNG, JPEG and WebP are stripped losslessly - "
        "pixel data is never re-encoded.",
    )
    p.add_argument("paths", nargs="+", type=Path, help="image files or directories")
    p.add_argument("-o", "--output", type=Path, metavar="DIR",
                   help="write cleaned copies into DIR, keeping original file names")
    p.add_argument("-i", "--in-place", action="store_true",
                   help="overwrite the original files (default: write NAME.clean.EXT next to them)")
    p.add_argument("-r", "--recursive", action="store_true", help="descend into directories")
    p.add_argument("-n", "--dry-run", "--inspect", dest="dry_run", action="store_true",
                   help="list the metadata found (AI-related items flagged) and write nothing")
    p.add_argument("-f", "--force", action="store_true", help="overwrite existing output files")
    p.add_argument("--suffix", default=".clean", help="suffix for default output names (default: .clean)")
    p.add_argument("--strip-icc", action="store_true",
                   help="also remove the ICC colour profile (may change how colours render)")
    p.add_argument("--no-keep-orientation", action="store_true",
                   help="drop the EXIF orientation tag too (rotated photos may display sideways)")
    p.add_argument("-v", "--verbose", action="store_true", help="list every removed item")
    p.add_argument("-q", "--quiet", action="store_true", help="only print errors")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _discover(paths: List[Path], recursive: bool) -> Iterator[Tuple[Path, Optional[Path]]]:
    """Yield (file, root_dir_it_was_found_under)."""
    for path in paths:
        if path.is_dir():
            it = path.rglob("*") if recursive else path.glob("*")
            for f in sorted(it):
                if f.is_file() and f.suffix.lower() in EXTENSIONS:
                    yield f, path
        else:
            yield path, None


def _destination(src: Path, root: Optional[Path], args: argparse.Namespace) -> Path:
    if args.in_place:
        return src
    if args.output:
        rel = src.relative_to(root).parent if root else Path()
        return args.output / rel / src.name
    return src.with_name(src.stem + args.suffix + src.suffix)


def _write_atomic(dest: Path, data: bytes, mode: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".tmp-", suffix=dest.suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, dest)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _describe(result: Result) -> str:
    n = len(result.removed)
    if n == 0:
        return "no metadata found"
    s = f"removed {n} item{'s' if n != 1 else ''}"
    if result.ai_count:
        s += f", {result.ai_count} AI-related"
    return s


def _print_items(result: Result) -> None:
    for item in result.removed:
        flag = f"  [AI: {item.ai}]" if item.ai else ""
        print(f"    - {item.where} ({item.size} B){flag}")
        if item.preview:
            print(f"        {item.preview}")


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.in_place and args.output:
        print("error: --in-place and --output are mutually exclusive", file=sys.stderr)
        return 2

    opts = Options(keep_icc=not args.strip_icc, keep_orientation=not args.no_keep_orientation)
    done = failed = skipped = 0

    for src, root in _discover(args.paths, args.recursive):
        if not src.exists():
            print(f"error: {src}: no such file", file=sys.stderr)
            failed += 1
            continue
        dest = _destination(src, root, args)
        if (not args.in_place and not args.output and not args.dry_run
                and src.stem.endswith(args.suffix)):
            continue  # already a cleaned copy from an earlier run
        if not args.dry_run and not args.in_place:
            if dest.resolve() == src.resolve():
                print(f"error: {src}: output would overwrite the input (use --in-place)",
                      file=sys.stderr)
                failed += 1
                continue
            if dest.exists() and not args.force:
                if not args.quiet:
                    print(f"skip  {src}: {dest} exists (use --force)")
                skipped += 1
                continue

        try:
            original = src.read_bytes()
            result = clean_bytes(original, opts)
            if not args.dry_run and not (args.in_place and result.data == original):
                _write_atomic(dest, result.data, stat.S_IMODE(src.stat().st_mode))
        except (MetadataError, OSError) as exc:
            print(f"error: {src}: {exc}", file=sys.stderr)
            failed += 1
            continue

        done += 1
        if args.quiet:
            continue
        target = "" if args.dry_run else f" -> {dest}" if dest != src else ""
        print(f"{src}{target}: {_describe(result)}")
        if args.dry_run or args.verbose:
            _print_items(result)
        for note in result.notes:
            print(f"    note: {note}")

    if not args.quiet:
        verb = "inspected" if args.dry_run else "cleaned"
        print(f"\n{done} {verb}, {skipped} skipped, {failed} failed")
        if done and not args.dry_run:
            print(WATERMARK_NOTE)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
