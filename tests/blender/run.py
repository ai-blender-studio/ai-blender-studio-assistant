# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside Blender. Start it with tests/run_blender_tests.py, which isolates Blender's user folder."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Never touch the real shared password file, even when this script is started by hand. The folder is only made
# when nobody chose one, and removed at the end.
own_folder = None
if not os.environ.get("BSA_TOKEN_FILE"):
    own_folder = tempfile.TemporaryDirectory(prefix="bsa-token-")
    os.environ["BSA_TOKEN_FILE"] = str(Path(own_folder.name) / "token")

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "addon"))

suite = unittest.defaultTestLoader.discover(str(HERE), pattern="test_*.py", top_level_dir=str(HERE))
result = unittest.TextTestRunner(verbosity=2).run(suite)
if own_folder is not None:
    own_folder.cleanup()
sys.exit(0 if result.wasSuccessful() else 1)
