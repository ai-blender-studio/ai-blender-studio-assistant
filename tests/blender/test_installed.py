# SPDX-License-Identifier: GPL-3.0-or-later
"""The add-on as users get it: built with `extension build`, installed into the runner's temporary user folder,
enabled, then driven through its operators and preferences."""

import importlib
import os
import socket
import unittest

import addon_utils
import bpy

from test_server import exchange, req

MODULE = "bl_ext.user_default.blender_studio_assistant"
INSTALLED = os.path.isdir(os.path.join(bpy.utils.user_resource("EXTENSIONS"), "user_default", "blender_studio_assistant"))


@unittest.skipUnless(INSTALLED, "not installed; run through tests/run_blender_tests.py")
class TestInstalledAddon(unittest.TestCase):
    def test_operators_start_and_stop_server_on_the_preference_port(self):
        self.assertIsNotNone(addon_utils.enable(MODULE, default_set=True))
        self.addCleanup(addon_utils.disable, MODULE, default_set=True)
        prefs = bpy.context.preferences.addons[MODULE].preferences
        self.assertEqual(prefs.port, 9880)  # shipped default
        with socket.create_server(("127.0.0.1", 0)) as s:
            prefs.port = s.getsockname()[1]  # never bind the real default in tests

        self.assertEqual(bpy.ops.bsa.server_start(), {"FINISHED"})
        server = importlib.import_module(MODULE + ".server")
        srv = server.current()
        self.assertEqual(srv.port, prefs.port)
        out, errs = exchange(srv, [req(1, "ping")])
        self.assertEqual(errs, [])
        self.assertTrue(out[0]["result"]["pong"])

        self.assertEqual(bpy.ops.bsa.server_stop(), {"FINISHED"})
        self.assertIsNone(server.current())
