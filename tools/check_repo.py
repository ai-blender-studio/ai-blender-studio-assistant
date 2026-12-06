# SPDX-License-Identifier: GPL-3.0-or-later
"""Consistency checks run in CI and before every release. Standard library only.

    python tools/check_repo.py            # versions match, LICENSE copies identical
    python tools/check_repo.py v0.2.0     # also: tag matches the version, CHANGELOG has a section for it
"""

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_versions():
    addon = tomllib.loads((ROOT / "addon/blender_studio_assistant/blender_manifest.toml").read_text("utf-8"))
    server = tomllib.loads((ROOT / "mcp_server/pyproject.toml").read_text("utf-8"))
    return addon["version"], server["project"]["version"]


def problems(tag=None):
    found = []
    addon_v, server_v = read_versions()
    if addon_v != server_v:
        found.append(f"version mismatch: add-on manifest {addon_v} != mcp_server/pyproject.toml {server_v}")
    if not re.fullmatch(r"\d+\.\d+\.\d+", addon_v):
        found.append(f"version {addon_v!r} is not MAJOR.MINOR.PATCH")
    if (ROOT / "LICENSE").read_bytes() != (ROOT / "mcp_server/LICENSE").read_bytes():
        found.append("mcp_server/LICENSE differs from LICENSE (copy it again)")
    coc = ROOT / "CODE_OF_CONDUCT.md"
    if coc.exists() and "MAINTAINER_CONTACT" in coc.read_text("utf-8"):
        found.append("CODE_OF_CONDUCT.md still has the MAINTAINER_CONTACT placeholder; add the real contact")
    if tag is not None:
        if tag != f"v{addon_v}":
            found.append(f"tag {tag!r} does not match version v{addon_v}")
        changelog = (ROOT / "CHANGELOG.md").read_text("utf-8")
        if not re.search(rf"^## \[{re.escape(addon_v)}\] - \d{{4}}-\d{{2}}-\d{{2}}$", changelog, re.MULTILINE):
            found.append(f"CHANGELOG.md has no '## [{addon_v}] - YYYY-MM-DD' section")
    return found


def main():
    found = problems(sys.argv[1] if len(sys.argv) > 1 else None)
    for p in found:
        print("ERROR:", p)
    if not found:
        print("OK: version", read_versions()[0])
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
