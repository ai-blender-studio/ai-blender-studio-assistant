# SPDX-License-Identifier: GPL-3.0-or-later
"""Find and remove image metadata that could show whose computer made an image. Standard library only.

    python tools/image_metadata.py check FILE...   # exit 1 if a file carries more than pixels and colour
    python tools/image_metadata.py strip FILE...   # remove that in place; the pixel data is kept byte for byte

Blender writes render metadata into JPEG comments, among them the full path of the .blend file
(C:\\Users\\<name>\\AppData\\...). Only what is needed to show the pixels in the right colours is kept:
- JPEG: JFIF header, ICC colour profile, Adobe colour-transform marker, tables, frame and scan data;
- PNG: the critical chunks and the colour and pixel-size chunks.
Everything else (comments, Exif, XMP, text chunks, timestamps, data after the image) is reported or removed.
Reports never repeat the metadata itself, so a CI log does not publish it again.
"""

import re
import sys
import zlib
from pathlib import Path

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"cHRM", b"gAMA", b"iCCP", b"sBIT", b"sRGB", b"cICP",
            b"mDCV", b"cLLI", b"pHYs"}
JPEG_TABLES_AND_FRAMES = {0xC4, 0xCC, 0xDB, 0xDC, 0xDD} | {m for m in range(0xC0, 0xD0) if m not in (0xC4, 0xC8, 0xCC)}
JPEG_KEPT_APP = {0xE0: (b"JFIF\0", b"JFXX\0"), 0xE2: (b"ICC_PROFILE\0",), 0xEE: (b"Adobe",)}
# Looked for in the text of the metadata that is kept (colour profiles), as a second line of defence.
LOCAL_LOOKING = re.compile(rb"[A-Za-z]:[\\/]|/(?:Users|home|tmp|var|private|mnt|Volumes)/|AppData|\.blend\b|Blender:",
                           re.IGNORECASE)


def _local_looking(data):
    return any(LOCAL_LOOKING.search(run) for run in re.findall(rb"[ -~]{4,}", data.replace(b"\0", b"")))


def _jpeg_parts(data):
    """Split a JPEG into (marker, bytes) parts in file order; marker None is entropy-coded (pixel) data.
    Returns (parts, trailing bytes after the end-of-image marker)."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG file")
    parts, i = [(0xD8, data[:2])], 2
    while i < len(data):
        if data[i] != 0xFF or i + 1 >= len(data):
            raise ValueError(f"broken JPEG: no marker at byte {i}")
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker == 0xD9:
            parts.append((marker, data[i:i + 2]))
            return parts, data[i + 2:]
        end = i + 2 + int.from_bytes(data[i + 2:i + 4], "big")
        parts.append((marker, data[i:end]))
        i = end
        if marker == 0xDA:  # scan data runs to the next marker that is not a stuffed 0xFF00 or a restart marker
            j = i
            while True:
                j = data.index(b"\xff", j)
                following = data[j + 1] if j + 1 < len(data) else 0xD9
                if following == 0x00 or 0xD0 <= following <= 0xD7 or following == 0xFF:
                    j += 1 if following == 0xFF else 2
                    continue
                break
            parts.append((None, data[i:j]))
            i = j
    raise ValueError("broken JPEG: no end-of-image marker")


def _jpeg_keep(marker, segment):
    if marker in (None, 0xD8, 0xD9, 0xDA) or marker in JPEG_TABLES_AND_FRAMES:
        return True
    return any(segment[4:].startswith(p) for p in JPEG_KEPT_APP.get(marker, ()))


def _jpeg_name(marker, segment):
    if marker == 0xFE:
        return "JPEG comment (COM)"
    if 0xE0 <= marker <= 0xEF:
        label = re.match(rb"[A-Za-z0-9 _\-]{2,16}", segment[4:20])
        return f"JPEG APP{marker - 0xE0} segment" + (f" ({label.group().decode()})" if label else "")
    return f"JPEG marker FF{marker:02X}"


def _png_chunks(data):
    if data[:8] != PNG_SIGNATURE:
        raise ValueError("not a PNG file")
    chunks, i = [], 8
    while i < len(data):
        length = int.from_bytes(data[i:i + 4], "big")
        kind, end = data[i + 4:i + 8], i + 12 + length
        if end > len(data):
            raise ValueError("broken PNG: chunk runs past the end")
        chunks.append((kind, data[i:end]))
        i = end
        if kind == b"IEND":
            return chunks, data[i:]
    raise ValueError("broken PNG: no IEND chunk")


def _split(path):
    """(kept parts, removed [(name, bytes)], problems with kept parts, new file bytes)."""
    data = Path(path).read_bytes()
    removed, problems = [], []
    if data[:2] == b"\xff\xd8":
        parts, trailing = _jpeg_parts(data)
        kept = [(m, s) for m, s in parts if _jpeg_keep(m, s)]
        removed = [(_jpeg_name(m, s), s) for m, s in parts if not _jpeg_keep(m, s)]
        problems = [f"{_jpeg_name(m, s)} contains text that looks like a local path or file name"
                    for m, s in kept if m is not None and 0xE0 <= m <= 0xEF and _local_looking(s)]
        new = b"".join(s for _, s in kept)
    elif data[:8] == PNG_SIGNATURE:
        chunks, trailing = _png_chunks(data)
        kept = [(k, c) for k, c in chunks if k in PNG_KEEP]
        removed = [(f"PNG {k.decode('latin-1')} chunk", c) for k, c in chunks if k not in PNG_KEEP]
        for kind, chunk in kept:
            body = chunk[8:-4]
            if kind == b"iCCP":
                body = zlib.decompress(body.split(b"\0", 1)[1][1:])
            if kind != b"IDAT" and _local_looking(body):
                problems.append(f"PNG {kind.decode()} chunk contains text that looks like a local path or file name")
        new = PNG_SIGNATURE + b"".join(c for _, c in kept)
    else:
        raise ValueError(f"{path}: not a JPEG or PNG file")
    if trailing:
        removed.append(("data after the end of the image", trailing))
    return removed, problems, new


def find_leaks(path):
    """What in this image is more than pixels and colour; [] when it is clean."""
    removed, problems, _ = _split(path)
    return [f"{name}, {len(raw)} bytes" for name, raw in removed] + problems


def strip(path):
    """Remove everything find_leaks reports that can be removed; the pixel data is not re-encoded.
    Returns the names of what was removed. Raises if something sensitive remains in a kept part."""
    removed, problems, new = _split(path)
    if problems:
        raise ValueError(f"{path}: cannot strip safely: {problems}")
    if removed:
        Path(path).write_bytes(new)
    return [name for name, _ in removed]


def main(argv):
    if len(argv) < 2 or argv[0] not in ("check", "strip"):
        print(__doc__)
        return 2
    failed = False
    for name in argv[1:]:
        if argv[0] == "strip":
            gone = strip(name)
            print(f"{name}: removed {gone}" if gone else f"{name}: nothing to remove")
        leaks = find_leaks(name)
        failed |= bool(leaks)
        print(f"{name}: " + ("; ".join(leaks) if leaks else "clean"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
