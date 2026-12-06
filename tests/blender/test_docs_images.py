# SPDX-License-Identifier: GPL-3.0-or-later
"""Documentation images made by tools/docs_visuals.py must not say whose computer made them.

A separate Blender renders a .blend saved in a temporary folder twice: once with Blender's own settings, which
write the .blend's full path into the JPEG (so the check must find it there), and once through docs_visuals, whose
image must carry no metadata at all."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import docs_visuals  # noqa: E402
import image_metadata  # noqa: E402

BLENDER_DEFAULTS = """
import bpy
scene = bpy.context.scene
scene.render.engine, scene.cycles.device, scene.cycles.samples = "CYCLES", "CPU", 1
scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 64, 36, 100
scene.render.image_settings.file_format = "JPEG"
scene.render.filepath = {out!r}
bpy.ops.render.render(write_still=True)
"""


class TestDocsImages(unittest.TestCase):
    def test_docs_render_carries_no_local_path(self):
        with tempfile.TemporaryDirectory(prefix="bsa-docs-") as tmp:
            blend = Path(tmp) / "private_project.blend"
            bpy.ops.wm.save_as_mainfile(filepath=str(blend), copy=True)

            default = Path(tmp) / "default.jpg"
            subprocess.run([bpy.app.binary_path, "--background", "--factory-startup", str(blend), "--python-expr",
                            BLENDER_DEFAULTS.format(out=str(default))], check=True, capture_output=True)
            self.assertIn(b"private_project.blend", default.read_bytes())  # Blender's defaults write the path
            self.assertTrue(any("JPEG comment" in leak for leak in image_metadata.find_leaks(default)))

            docs = Path(tmp) / "docs.jpg"
            docs_visuals.render_still(bpy.app.binary_path, blend, docs, quick=True)
            data = docs.read_bytes()
            self.assertEqual(image_metadata.find_leaks(docs), [])
            for secret in (b"private_project", tmp.encode(), Path(tmp).name.encode(), b"Blender:"):
                self.assertNotIn(secret, data)
            self.assertEqual(data[:2] + data[-2:], b"\xff\xd8\xff\xd9")  # still a whole JPEG


if __name__ == "__main__":
    unittest.main()
