# SPDX-License-Identifier: GPL-3.0-or-later
"""Commands against Blender's factory startup scene (Cube, Camera, Light)."""

import json
import unittest

from blender_studio_assistant.commands import dispatch
from blender_studio_assistant.commands.scene import inspect_scene


class TestPing(unittest.TestCase):
    def test_ping(self):
        result, error = dispatch("ping", {})
        self.assertIsNone(error)
        self.assertTrue(result["pong"])
        self.assertEqual(result["protocol"], 1)
        self.assertRegex(result["addon_version"], r"^\d+\.\d+\.\d+")
        self.assertTrue(result["background"])


class TestInspectScene(unittest.TestCase):
    def test_factory_scene(self):
        r = inspect_scene()
        self.assertEqual(r["object_count"], 3)
        self.assertEqual(r["objects_by_type"], {"MESH": 1, "CAMERA": 1, "LIGHT": 1})
        self.assertEqual(r["camera"], "Camera")
        self.assertEqual(r["collections"]["name"], "Scene Collection")
        self.assertEqual([c["name"] for c in r["collections"]["children"]], ["Collection"])
        self.assertEqual(r["collections"]["children"][0]["objects"], 3)
        cube = next(o for o in r["objects"] if o["name"] == "Cube")
        self.assertEqual(cube["materials"], ["Material"])
        self.assertEqual(cube["dimensions"], [2.0, 2.0, 2.0])
        self.assertFalse(r["objects_truncated"])
        json.dumps(r)  # must be JSON-safe

    def test_limit_and_include_objects(self):
        r = inspect_scene(limit=1)
        self.assertEqual(len(r["objects"]), 1)
        self.assertTrue(r["objects_truncated"])
        self.assertNotIn("objects", inspect_scene(include_objects=False))

    def test_bad_values_are_command_errors(self):
        for params in ({"limit": -1}, {"limit": True}, {"limit": "5"}, {"scene": "Nope"}):
            with self.subTest(params=params):
                result, error = dispatch("scene.inspect", params)
                self.assertIsNone(result)
                self.assertEqual(error["type"], "CommandError")
                self.assertNotIn("traceback", error)


class TestDispatch(unittest.TestCase):
    def test_unknown_command(self):
        _, error = dispatch("nope", {})
        self.assertEqual(error["type"], "CommandError")
        self.assertIn("ping", error["message"])  # lists what is available

    def test_unknown_param(self):
        _, error = dispatch("ping", {"x": 1})
        self.assertEqual(error["type"], "CommandError")
        self.assertIn("bad params", error["message"])
