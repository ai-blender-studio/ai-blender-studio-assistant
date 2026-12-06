# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the GUI timer test: a real Blender window (not --background), so commands go through the same
bpy.app.timers path a user's Blender uses. Factory settings, an empty temporary user folder, a free port,
and the add-on built and installed exactly as released. Your own preferences, add-ons, sessions and files
are never touched.

On Linux CI it runs under a virtual display, so no window appears anywhere:

    xvfb-run -a python tests/run_gui_tests.py /path/to/blender

Elsewhere a Blender window opens for a few seconds. Exit code 0 only when every check passed;
a missing result or a hung Blender is a failure, never a skip.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from run_blender_tests import ROOT, find_blender, install_addon

TIMEOUT = 180  # seconds; Blender must finish well before this


def main():
    blender = find_blender()
    with tempfile.TemporaryDirectory(prefix="bsa-gui-") as user_dir:
        result_file = Path(user_dir) / "gui_result.json"
        env = {**os.environ, "BLENDER_USER_RESOURCES": user_dir, "BSA_GUI_RESULT": str(result_file),
               "BSA_TOKEN_FILE": str(Path(user_dir) / "token")}  # never the real password file
        install_addon(blender, env, user_dir)
        cmd = [blender, "--factory-startup", "--python-exit-code", "1",
               "--python", str(ROOT / "tests" / "gui" / "gui_harness.py")]
        try:
            code = subprocess.run(cmd, env=env, timeout=TIMEOUT).returncode
        except subprocess.TimeoutExpired:
            print(f"FAIL: Blender did not finish within {TIMEOUT} s (timers never ran, or it hung)")
            return 1
        if not result_file.exists():
            print(f"FAIL: Blender exited with code {code} without writing a result")
            return 1
        result = json.loads(result_file.read_text("utf-8"))

    print("\n=== GUI timer test ===")
    for key, value in result["info"].items():
        print(f"  info  {key}: {value}")
    failed = [name for name, c in result["checks"].items() if not c["ok"]]
    for name, c in result["checks"].items():
        print(f"  {'PASS' if c['ok'] else 'FAIL'}  {name}" + (f"  ({c['detail']})" if c["detail"] else ""))
    ok = bool(result["checks"]) and not failed and code == 0
    print(f"=== {'OK' if ok else 'FAILED'}: {len(result['checks']) - len(failed)}/{len(result['checks'])} checks passed,"
          f" Blender exit code {code} ===")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
