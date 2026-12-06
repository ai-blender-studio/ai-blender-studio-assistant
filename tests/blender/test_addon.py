# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

import bpy

import blender_studio_assistant as addon


class TestRegister(unittest.TestCase):
    def test_register_unregister(self):
        addon.register()
        try:
            for name in ("BSA_OT_server_start", "BSA_OT_server_stop", "BSA_PT_panel"):
                self.assertTrue(hasattr(bpy.types, name), name)
        finally:
            addon.unregister()
        self.assertFalse(hasattr(bpy.types, "BSA_PT_panel"))
