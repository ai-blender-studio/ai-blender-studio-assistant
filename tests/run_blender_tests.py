# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the in-Blender test suite in a throwaway Blender: factory settings and an empty temporary user folder,
so your own preferences, add-ons and open sessions are never touched.

    python tests/run_blender_tests.py "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"

or set BLENDER_BIN, or have `blender` on PATH. The add-on is also built and installed into the temporary
user folder, so test_installed.py can check it the way users get it.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build_release import normalize_zip  # noqa: E402  (test the exact zip format we release)


def find_blender():
    blender = (sys.argv[1] if len(sys.argv) > 1 else None) or os.environ.get("BLENDER_BIN") or shutil.which("blender")
    if not blender:
        sys.exit("Blender not found: pass its path, set BLENDER_BIN, or put blender on PATH")
    return blender


def install_addon(blender, env, user_dir):
    """Build the extension, rewrite it exactly as releases are, and install it into the temporary user folder."""
    package = os.path.join(user_dir, "blender_studio_assistant.zip")

    def blender_command(*args):
        subprocess.run([blender, "--factory-startup", "--command", *args], env=env, check=True)

    blender_command("extension", "build", "--source-dir", str(ROOT / "addon" / "blender_studio_assistant"),
                    "--output-filepath", package)
    normalize_zip(package)
    blender_command("extension", "install-file", "-r", "user_default", package)


def main():
    blender = find_blender()
    with tempfile.TemporaryDirectory(prefix="bsa-test-") as user_dir:
        # Temporary password file: tests never read or create the real one.
        env = {**os.environ, "BLENDER_USER_RESOURCES": user_dir, "BSA_TOKEN_FILE": os.path.join(user_dir, "token"),
               "BSA_EXPECT_INSTALLED": "1"}
        install_addon(blender, env, user_dir)
        cmd = [blender, "--background", "--factory-startup", "--python-exit-code", "1",
               "--python", str(ROOT / "tests" / "blender" / "run.py")]
        return subprocess.run(cmd, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
