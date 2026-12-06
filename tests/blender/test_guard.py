# SPDX-License-Identifier: GPL-3.0-or-later
"""Destructive requests are refused while a code-running AI add-on is enabled.

Uses fake add-ons named like ahujasid 'Blender MCP' (a legacy add-on) and Blender Lab 'MCP' (an extension),
written only into the runner's temporary Blender user folder. The real add-ons are never touched.
"""

import os
import shutil
import sys
import unittest
from pathlib import Path

import addon_utils
import bpy

from blender_studio_assistant import pending
from test_objects import ObjectTestCase, fails, run

UNDER_RUNNER = os.environ.get("BSA_EXPECT_INSTALLED") == "1"


def require_temporary_user_folder(test):
    user_dir = os.environ.get("BLENDER_USER_RESOURCES", "")
    scripts = bpy.utils.user_resource("SCRIPTS")
    if not (UNDER_RUNNER and user_dir and Path(scripts).is_relative_to(user_dir)):
        if UNDER_RUNNER:
            test.fail("the runner should give Blender a temporary user folder")
        test.skipTest("writes fake add-ons; only runs inside tests/run_blender_tests.py's temporary user folder")


def fake_legacy_addon(test):
    """Enable a fake add-on named 'Blender MCP' (like ahujasid's) until the test ends."""
    addons = Path(bpy.utils.user_resource("SCRIPTS", path="addons", create=True))
    (addons / "bsa_fake_blender_mcp.py").write_text(
        'bl_info = {"name": "Blender MCP", "blender": (4, 2, 0), "category": "Interface"}\n'
        "def register(): pass\ndef unregister(): pass\n")
    test.addCleanup((addons / "bsa_fake_blender_mcp.py").unlink)
    if str(addons) not in sys.path:  # factory settings leave the user add-on folder off the import path
        sys.path.append(str(addons))
        test.addCleanup(sys.path.remove, str(addons))
    test.addCleanup(sys.modules.pop, "bsa_fake_blender_mcp", None)
    addon_utils.modules(refresh=True)
    test.assertIsNotNone(addon_utils.enable("bsa_fake_blender_mcp", default_set=True))
    test.addCleanup(addon_utils.disable, "bsa_fake_blender_mcp", default_set=True)


def fake_extension(test, ext_id="bsa_fake_lab", name="MCP"):
    """Enable a fake extension (by default named 'MCP', like Blender Lab's) until the test ends."""
    ext = Path(bpy.utils.user_resource("EXTENSIONS", path="user_default", create=True)) / ext_id
    ext.mkdir()
    test.addCleanup(shutil.rmtree, ext)
    (ext / "blender_manifest.toml").write_text(
        f'schema_version = "1.0.0"\nid = "{ext_id}"\nversion = "1.0.0"\nname = "{name}"\n'
        'tagline = "Fake for tests"\nmaintainer = "tests"\ntype = "add-on"\nblender_version_min = "4.2.0"\n'
        'license = ["SPDX:GPL-3.0-or-later"]\n')
    (ext / "__init__.py").write_text("def register(): pass\ndef unregister(): pass\n")
    addon_utils.modules(refresh=True)
    module = f"bl_ext.user_default.{ext_id}"
    test.assertIsNotNone(addon_utils.enable(module, default_set=True))
    test.addCleanup(addon_utils.disable, module, default_set=True)
    test.addCleanup(sys.modules.pop, module, None)


class TestCodeRunningAddonGuard(ObjectTestCase):
    def setUp(self):
        require_temporary_user_folder(self)
        super().setUp()
        pending.clear()
        self.addCleanup(pending.clear)
        run("object.create", objects=[{"type": "cube", "name": "T_guard", "location": [0, 0, 1]}])

    def test_no_code_running_addons_in_factory_settings(self):
        self.assertEqual(pending.code_running_addons(), [])

    def test_ahujasid_like_addon_blocks_destructive_requests(self):
        fake_legacy_addon(self)
        self.assertEqual(pending.code_running_addons(), ["ahujasid blender-mcp (bsa_fake_blender_mcp)"])
        self.assertIn("refused: add-ons that run arbitrary Python", fails("object.apply_transform", name="T_guard"))
        self.assertEqual(pending.waiting(), [])
        run("object.transform", name="T_guard", location=[1, 0, 0])  # non-destructive tools still work

    def test_blender_lab_like_extension_blocks_destructive_requests(self):
        fake_extension(self)
        self.assertEqual(pending.code_running_addons(), ["Blender Lab MCP (bl_ext.user_default.bsa_fake_lab)"])
        self.assertIn("refused", fails("object.apply_transform", name="T_guard"))

    def test_blender_lab_extension_id_is_recognised_even_if_renamed(self):
        fake_extension(self, ext_id="mcp", name="Some Other Name")
        self.assertEqual(pending.code_running_addons(), ["Blender Lab MCP (bl_ext.user_default.mcp)"])

    def test_refusal_message_warns_about_saved_preferences(self):
        fake_legacy_addon(self)
        msg = fails("object.apply_transform", name="T_guard")
        self.assertIn("separate profile", msg)
        self.assertIn("saved permanently", msg)

    def test_enabled_while_waiting_blocks_the_confirm(self):
        rid = run("object.apply_transform", name="T_guard")["request_id"]
        fake_legacy_addon(self)
        req = pending.confirm(rid)
        self.assertEqual(req.status, "failed")
        self.assertIn("refused", req.error)
        self.assertEqual(list(bpy.data.objects["T_guard"].location), [0.0, 0.0, 1.0])
