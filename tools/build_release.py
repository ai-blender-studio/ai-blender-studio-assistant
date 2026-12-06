# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the release artifacts: the Blender extension zip, the MCP server wheel and sdist, and SHA256SUMS.

    python tools/build_release.py --blender "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe" --out dist

Reproducible: the same source, Blender version and uv version give byte-identical files. The extension zip is
rewritten with sorted, uncompressed entries and fixed timestamps; uv gets a fixed SOURCE_DATE_EPOCH.
"""

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_repo import ROOT, problems, read_versions  # noqa: E402

FIXED_EPOCH = "315532800"  # 1980-01-01 00:00 UTC, the earliest time a zip entry can hold


def normalize_zip(path):
    """Sorted entries, fixed time and permissions, no compression: no zlib or file-mtime differences leak in."""
    with zipfile.ZipFile(path) as src:
        entries = sorted((i.filename, src.read(i)) for i in src.infolist() if not i.is_dir())
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as dst:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            dst.writestr(info, data)


def build(blender, out):
    version = read_versions()[0]
    with tempfile.TemporaryDirectory(prefix="bsa-build-") as user_dir:
        addon_zip = out / f"blender_studio_assistant-{version}.zip"
        env = {**os.environ, "BLENDER_USER_RESOURCES": user_dir}  # never touch the real Blender user folder
        subprocess.run(
            [blender, "--factory-startup", "--command", "extension", "build",
             "--source-dir", str(ROOT / "addon" / "blender_studio_assistant"), "--output-filepath", str(addon_zip)],
            env=env, check=True)
    normalize_zip(addon_zip)
    subprocess.run(
        ["uv", "build", "--project", str(ROOT / "mcp_server"), "--out-dir", str(out), "--no-build-logs"],
        env={**os.environ, "SOURCE_DATE_EPOCH": FIXED_EPOCH}, check=True)
    # uv writes a .gitignore into the output folder; it is not an artifact.
    artifacts = sorted(p for p in out.iterdir() if p.is_file() and not p.name.startswith(".") and p.name != "SHA256SUMS")
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in artifacts]
    (out / "SHA256SUMS").write_text("".join(lines), "utf-8", newline="\n")
    return artifacts


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--blender", required=True, help="Blender executable used for `extension build`")
    ap.add_argument("--out", type=Path, default=ROOT / "dist", help="output folder; must be empty or missing")
    args = ap.parse_args()
    found = problems()
    if found:
        sys.exit("Repository check failed:\n  " + "\n  ".join(found))
    args.out.mkdir(parents=True, exist_ok=True)
    if any(args.out.iterdir()):
        sys.exit(f"{args.out} is not empty; use a new folder so old artifacts cannot slip into a release")
    for p in build(args.blender, args.out.resolve()):
        print("built", p.name)
    print((args.out / "SHA256SUMS").read_text("utf-8"), end="")


if __name__ == "__main__":
    main()
