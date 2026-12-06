# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside Blender. Start it with tests/run_blender_tests.py, which isolates Blender's user folder."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

# Never touch the real shared password file, even when this script is started by hand.
os.environ.setdefault("BSA_TOKEN_FILE", str(Path(tempfile.mkdtemp(prefix="bsa-token-")) / "token"))

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "addon"))

suite = unittest.defaultTestLoader.discover(str(HERE), pattern="test_*.py", top_level_dir=str(HERE))
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
