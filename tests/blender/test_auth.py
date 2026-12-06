# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared password file: location, creation, permissions, regeneration, comparison."""

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blender_studio_assistant import auth


class TestTokenPath(unittest.TestCase):
    def test_override(self):
        with mock.patch.dict(os.environ, {"BSA_TOKEN_FILE": "/some/where/token"}):
            self.assertEqual(auth.token_path(), Path("/some/where/token"))

    def test_default_is_outside_any_project(self):
        env = {k: v for k, v in os.environ.items() if k != "BSA_TOKEN_FILE"}
        with mock.patch.dict(os.environ, env, clear=True):
            path = auth.token_path()
        self.assertEqual(path.name, "token")
        self.assertEqual(path.parent.name, "ai-blender-studio")
        if sys.platform == "win32":
            self.assertEqual(path.parent.parent, Path(os.environ["APPDATA"]))


class TestTokenFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sub" / "token"

    def test_created_once_then_reused(self):
        self.assertIsNone(auth.read_token(self.path))
        first = auth.load_or_create(self.path)
        self.assertGreaterEqual(len(first), 43)  # 32 random bytes, base64url
        self.assertEqual(auth.load_or_create(self.path), first)
        self.assertEqual(auth.read_token(self.path), first)

    def test_regenerate_replaces(self):
        first = auth.load_or_create(self.path)
        second = auth.regenerate(self.path)
        self.assertNotEqual(first, second)
        self.assertEqual(auth.read_token(self.path), second)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["token"])  # no temp files left

    def test_empty_file_counts_as_missing(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("\n")
        self.assertIsNone(auth.read_token(self.path))
        self.assertTrue(auth.load_or_create(self.path))

    @unittest.skipUnless(os.name == "posix", "POSIX permission bits")
    def test_only_owner_can_read_on_posix(self):
        auth.load_or_create(self.path)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)

    def test_existing_folder_permissions_are_never_changed(self):
        """BSA_TOKEN_FILE may point into a folder the user owns (even their home): leave it as it is."""
        self.path.parent.mkdir(parents=True)
        if os.name == "posix":
            os.chmod(self.path.parent, 0o755)
        before = stat.S_IMODE(self.path.parent.stat().st_mode)
        auth.load_or_create(self.path)
        auth.regenerate(self.path)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), before)


class TestMatches(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(auth.matches("abc", "abc"))
        for bad in ("abd", "ab", "abcd", "", None, 123, b"abc"):
            with self.subTest(bad=bad):
                self.assertFalse(auth.matches("abc", bad))
