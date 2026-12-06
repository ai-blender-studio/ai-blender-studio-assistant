# SPDX-License-Identifier: GPL-3.0-or-later
"""python -m unittest discover -s tests/tools -v   (standard library only, Python 3.11+)"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import check_repo  # noqa: E402


def make_repo(root, addon="1.2.3", server="1.2.3", changelog="## [1.2.3] - 2026-12-06\n", license_copy=b"GPL",
              coc="Report to conduct@example.org\n"):
    (root / "addon/blender_studio_assistant").mkdir(parents=True)
    (root / "mcp_server").mkdir()
    (root / "addon/blender_studio_assistant/blender_manifest.toml").write_text(f'version = "{addon}"\n')
    (root / "mcp_server/pyproject.toml").write_text(f'[project]\nversion = "{server}"\n')
    (root / "LICENSE").write_bytes(b"GPL")
    (root / "mcp_server/LICENSE").write_bytes(license_copy)
    (root / "CHANGELOG.md").write_text(changelog)
    (root / "CODE_OF_CONDUCT.md").write_text(coc)


class TestCheckRepo(unittest.TestCase):
    def check(self, tag=None, **files):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check_repo, "ROOT", Path(tmp)):
            make_repo(Path(tmp), **files)
            return check_repo.problems(tag)

    def test_consistent_repo(self):
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check("v1.2.3"), [])

    def test_each_problem_is_reported(self):
        self.assertIn("version mismatch", self.check(server="1.2.4")[0])
        self.assertIn("not MAJOR.MINOR.PATCH", self.check(addon="1.2", server="1.2")[0])
        self.assertIn("LICENSE", self.check(license_copy=b"other")[0])
        self.assertIn("placeholder", self.check(coc="Report to **MAINTAINER_CONTACT**.\n")[0])
        self.assertIn("does not match", self.check("v9.9.9")[0])
        self.assertIn("CHANGELOG", self.check("v1.2.3", changelog="## [Unreleased]\n")[0])

    def test_image_with_metadata(self):
        comment = b"Blender:File:C:\\Users\\someone\\project.blend"
        leaky = b"\xff\xd8\xff\xfe" + (len(comment) + 2).to_bytes(2, "big") + comment + b"\xff\xd9"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check_repo, "ROOT", Path(tmp)):
            make_repo(Path(tmp))
            (Path(tmp) / "docs/images").mkdir(parents=True)
            (Path(tmp) / "docs/images/render.jpg").write_bytes(leaky)
            found = check_repo.problems()
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("docs/images/render.jpg: JPEG comment (COM)"))
        self.assertNotIn("someone", found[0])


if __name__ == "__main__":
    unittest.main()
