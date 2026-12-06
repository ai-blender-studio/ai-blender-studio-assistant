# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

import bpy

import blender_studio_assistant as addon
from blender_studio_assistant import pending


class TestRegister(unittest.TestCase):
    def test_register_unregister(self):
        addon.register()
        try:
            for name in ("BSA_OT_server_start", "BSA_OT_server_stop", "BSA_OT_regenerate_token",
                         "BSA_OT_request_confirm", "BSA_OT_request_cancel", "BSA_PT_panel"):
                self.assertTrue(hasattr(bpy.types, name), name)
            self.assertIn(pending.on_load_pre, bpy.app.handlers.load_pre)
        finally:
            addon.unregister()
        self.assertFalse(hasattr(bpy.types, "BSA_PT_panel"))
        self.assertNotIn(pending.on_load_pre, bpy.app.handlers.load_pre)
