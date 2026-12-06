# SPDX-License-Identifier: GPL-3.0-or-later
"""End to end: MCP client -> MCP server (stdio) -> TCP -> add-on in a real, throwaway Blender
(factory settings, temporary user folder, temporary password file, a free port).

Needs BLENDER_BIN. Without it the test is skipped, except when REQUIRE_E2E=1 (CI): then it fails.

    cd mcp_server
    $env:BLENDER_BIN = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
    .venv\\Scripts\\python -m unittest discover -s ..\\tests\\e2e -v
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

BLENDER = os.environ.get("BLENDER_BIN")
REQUIRED = os.environ.get("REQUIRE_E2E") == "1"
HERE = Path(__file__).resolve().parent


class TestEndToEnd(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        if not BLENDER:
            if REQUIRED:
                self.fail("REQUIRE_E2E=1 but BLENDER_BIN is not set")
            self.skipTest("set BLENDER_BIN to run the end-to-end test")
        tmp = tempfile.TemporaryDirectory(prefix="bsa-e2e-")
        self.addCleanup(tmp.cleanup)
        with socket.create_server(("127.0.0.1", 0)) as s:
            self.port = s.getsockname()[1]
        self.stop_file = Path(tmp.name) / "stop"
        self.env = {**os.environ, "BLENDER_USER_RESOURCES": tmp.name, "BSA_PORT": str(self.port),
                    "BSA_STOP_FILE": str(self.stop_file), "BSA_TOKEN_FILE": str(Path(tmp.name) / "token")}
        self.blender = subprocess.Popen(
            [BLENDER, "--background", "--factory-startup", "--python-exit-code", "1",
             "--python", str(HERE / "blender_serve.py")],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self.stop_blender)  # runs before tmp.cleanup
        for line in self.blender.stdout:
            if line.startswith("BSA_READY"):
                break
        else:
            self.fail("Blender exited before it started serving")

    def stop_blender(self):
        if self.blender.poll() is None:
            self.stop_file.touch()
            try:
                self.blender.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                self.blender.kill()
                self.blender.communicate()
        return self.blender.returncode

    async def test_scene_control_through_mcp(self):
        params = StdioServerParameters(command=sys.executable, args=["-m", "blender_studio_assistant_mcp.server"],
                                       env=self.env)
        texts = []
        async with Client(params) as c:
            async def call(tool, args=None):
                r = await c.call_tool(tool, args or {})
                texts.append(json.dumps(r.structured_content) + " ".join(getattr(b, "text", "") for b in r.content))
                return r

            ping = await call("ping")
            created = await call("create_objects", {"objects": [
                {"type": "cylinder", "name": "Bottle", "dimensions": [0.05, 0.05, 0.15], "location": [0, 0, 0.075]},
                {"type": "plane", "name": "Floor", "dimensions": [1, 1, 0]}]})
            moved = await call("transform_object", {"name": "Bottle", "location": [0.2, 0, 0], "mode": "relative"})
            scaled = await call("transform_object", {"name": "Bottle", "scale": 2})
            info = await call("get_object", {"name": "Bottle"})
            selected = await call("select_objects", {"names": ["Bottle", "Floor"], "active": "Bottle"})
            applied = await call("apply_transform", {"name": "Bottle", "wait_seconds": 1})
            after = await call("get_object", {"name": "Bottle"})
            clash = await call("create_objects", {"objects": [{"type": "cube", "name": "Bottle"}]})
            missing = await call("get_object", {"name": "Botle"})
            # Phase 3: organize like "put the product in a Product collection"
            product = await call("create_collection", {"name": "Product"})
            moved_in = await call("move_to_collection", {"names": ["Bottle", "Floor"], "collection": "Product"})
            renamed = await call("rename_object", {"name": "Floor", "new_name": "Table"})
            copied = await call("duplicate_object", {"name": "Bottle", "new_name": "Bottle 2", "offset": [0.3, 0, 0]})
            products = await call("rename_collection", {"name": "Product", "new_name": "Products"})
            delete = await call("delete_objects", {"names": ["Bottle 2"], "wait_seconds": 1})
            # Phase 4: "make the bottle and the table red plastic"
            red = await call("create_material", {"name": "Red Plastic", "base_color": "#FF0000", "roughness": 0.4})
            painted = await call("assign_material", {"material": "Red Plastic", "objects": ["Bottle", "Table"]})
            kept = await call("assign_material", {"material": "Red Plastic", "objects": ["Cube"]})  # has "Material"
            shared = await call("update_material", {"name": "Red Plastic", "base_color": "#00FF00"})
            green = await call("update_material", {"name": "Red Plastic", "base_color": [0, 1, 0],
                                                   "allow_shared": True})
            bad_hex = await call("create_material", {"name": "Bad", "base_color": "#GG0000"})
            cube = await call("get_object", {"name": "Cube"})
            # Phase 5: "set up a hero product shot of the bottle"
            cam = await call("create_camera", {"name": "Product Cam", "lens_mm": 85})
            framed = await call("frame_camera", {"objects": ["Bottle"], "camera": "Product Cam", "view": "hero"})
            lit = await call("create_three_point_lighting", {"objects": ["Bottle"], "camera": "Product Cam"})
            accent = await call("create_light", {"name": "Accent", "type": "spot", "location": [0.5, -0.5, 0.6],
                                                 "target": "Bottle", "spot_size_deg": 30, "power": 100})
            dimmed = await call("update_light", {"name": "Accent", "power": 50, "color": "#FFE0C0"})
            active = await call("set_camera", {"name": "Product Cam", "make_scene_camera": True})
            wrong_setting = await call("update_light", {"name": "Accent", "angle_deg": 1})
            no_camera = await call("frame_camera", {"objects": ["Bottle"], "camera": "Nope"})
            mesh_camera = await call("set_camera", {"name": "Bottle", "lens_mm": 50})
            scene = await call("inspect_scene", {"include_objects": False})

        self.assertFalse(ping.is_error, ping.content)
        self.assertEqual(ping.structured_content["protocol"], 2)
        self.assertFalse(created.is_error, created.content)
        self.assertEqual([o["name"] for o in created.structured_content["created"]], ["Bottle", "Floor"])
        self.assertTrue(created.structured_content["undo_step"])
        self.assertEqual(moved.structured_content["object"]["location"], [0.2, 0.0, 0.075])
        self.assertEqual(scaled.structured_content["object"]["scale"], [2.0, 2.0, 2.0])
        self.assertEqual(info.structured_content["dimensions"], [0.1, 0.1, 0.3])
        self.assertEqual(info.structured_content["mesh"]["vertices"], 64)
        self.assertEqual(selected.structured_content["selected"], ["Bottle", "Floor"])
        # Nobody clicks Confirm here, so the request is cancelled and nothing changes.
        self.assertEqual(applied.structured_content["status"], "not_confirmed")
        self.assertEqual(after.structured_content["scale"], [2.0, 2.0, 2.0])
        self.assertTrue(clash.is_error)
        self.assertIn("already exists", clash.content[0].text)
        self.assertTrue(missing.is_error)
        self.assertIn("did you mean ['Bottle']", missing.content[0].text)
        self.assertFalse(product.is_error, product.content)
        self.assertEqual([o["collections"] for o in moved_in.structured_content["objects"]], [["Product"], ["Product"]])
        self.assertEqual(renamed.structured_content["object"]["name"], "Table")
        self.assertEqual(copied.structured_content["object"]["location"], [0.5, 0.0, 0.075])
        self.assertEqual(copied.structured_content["object"]["collections"], ["Product"])
        self.assertEqual(products.structured_content["collection"]["objects"], ["Bottle", "Bottle 2", "Table"])
        self.assertEqual(delete.structured_content["status"], "not_confirmed")  # nobody clicked Confirm
        self.assertFalse(red.is_error, red.content)
        self.assertEqual(red.structured_content["material"]["base_color_hex"], "#FF0000")
        self.assertEqual(red.structured_content["material"]["roughness"], 0.4)
        self.assertEqual([(o["materials"], o["visible_change"]) for o in painted.structured_content["objects"]],
                         [(["Red Plastic"], True), (["Red Plastic"], True)])
        self.assertEqual(kept.structured_content["objects"][0]["materials"], ["Material", "Red Plastic"])
        self.assertFalse(kept.structured_content["objects"][0]["visible_change"])  # the cube still shows "Material"
        self.assertTrue(shared.is_error)
        self.assertIn("is shared: objects ['Bottle', 'Cube', 'Table']", shared.content[0].text)
        self.assertEqual(green.structured_content["material"]["base_color_hex"], "#00FF00")
        self.assertEqual(green.structured_content["changed_shared"]["objects"], ["Bottle", "Cube", "Table"])
        self.assertTrue(bad_hex.is_error)  # the schema refuses it before Blender
        self.assertEqual(cube.structured_content["materials"], ["Material", "Red Plastic"])
        self.assertFalse(cam.is_error, cam.content)
        self.assertFalse(cam.structured_content["camera"]["is_scene_camera"])  # the factory Camera stays active
        self.assertFalse(framed.is_error, framed.content)
        self.assertEqual((framed.structured_content["view"], framed.structured_content["warnings"]), ("hero", []))
        self.assertEqual([l["name"] for l in lit.structured_content["lights"]], ["Key Light", "Fill Light", "Rim Light"])
        self.assertIn("other lights still light the scene: ['Light']", lit.structured_content["warnings"][0])
        self.assertEqual(accent.structured_content["light"]["type"], "spot")
        self.assertEqual((dimmed.structured_content["light"]["power"], dimmed.structured_content["light"]["color_hex"]),
                         (50.0, "#FFE0C0"))
        self.assertEqual(active.structured_content["previous_scene_camera"], "Camera")
        self.assertTrue(wrong_setting.is_error)
        self.assertIn("applies to sun lights, not to spot lights", wrong_setting.content[0].text)
        self.assertTrue(no_camera.is_error)
        self.assertIn("no object named 'Nope'", no_camera.content[0].text)
        self.assertTrue(mesh_camera.is_error)
        self.assertIn("'Bottle' is a mesh object, not a camera", mesh_camera.content[0].text)
        self.assertEqual(scene.structured_content["camera"], "Product Cam")
        # Cube, Camera, Light, Bottle, Table, Bottle 2 + Product Cam, three lights, Accent
        self.assertEqual(scene.structured_content["object_count"], 11)
        tree = scene.structured_content["collections"]["children"]
        self.assertIn("Products", [c["name"] for c in tree])
        token = Path(self.env["BSA_TOKEN_FILE"]).read_text().strip()
        self.assertTrue(token)
        for text in texts:
            self.assertNotIn(token, text)
        self.assertEqual(self.stop_blender(), 0)


if __name__ == "__main__":
    unittest.main()
