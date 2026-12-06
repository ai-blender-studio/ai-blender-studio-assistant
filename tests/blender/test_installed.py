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
# The runner installs the add-on and sets this, so a missing install fails instead of skipping quietly.
EXPECTED = os.environ.get("BSA_EXPECT_INSTALLED") == "1"


class TestInstalledAddon(unittest.TestCase):
    def setUp(self):
        if not INSTALLED:
            if EXPECTED:
                self.fail("the runner should have installed the add-on, but it is not installed")
            self.skipTest("not installed; run through tests/run_blender_tests.py")
        self.assertIsNotNone(addon_utils.enable(MODULE, default_set=True))
        self.addCleanup(addon_utils.disable, MODULE, default_set=True)
        self.prefs = bpy.context.preferences.addons[MODULE].preferences
        self.auth = importlib.import_module(MODULE + ".auth")
        self.server = importlib.import_module(MODULE + ".server")

    def start(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            self.prefs.port = s.getsockname()[1]  # never bind the real default in tests
        self.assertEqual(bpy.ops.bsa.server_start(), {"FINISHED"})
        self.addCleanup(bpy.ops.bsa.server_stop)
        return self.server.current()

    def test_operators_start_and_stop_server_on_the_preference_port(self):
        self.assertEqual(self.prefs.port, 9880)  # shipped default
        srv = self.start()
        self.assertEqual(srv.port, self.prefs.port)
        out, errs = exchange(srv, [req(1, "ping", _token=self.auth.read_token())])
        self.assertEqual(errs, [])
        self.assertTrue(out[0]["result"]["pong"])
        self.assertEqual(bpy.ops.bsa.server_stop(), {"FINISHED"})
        self.assertIsNone(self.server.current())

    def test_password_file_is_the_test_one_never_the_real_one(self):
        self.assertEqual(str(self.auth.token_path()), os.environ["BSA_TOKEN_FILE"])

    def test_regenerate_operator_replaces_the_password(self):
        srv = self.start()
        old = self.auth.read_token()
        self.assertEqual(bpy.ops.bsa.regenerate_token(), {"FINISHED"})
        new = self.auth.read_token()
        self.assertNotEqual(old, new)
        out, _ = exchange(srv, [req(1, "ping", _token=old)])
        self.assertEqual(out[0]["error"]["type"], "AuthError")
        out, _ = exchange(srv, [req(2, "ping", _token=new)])
        self.assertTrue(out[0]["ok"])

    def test_confirm_operator_runs_a_waiting_request(self):
        srv = self.start()
        token = self.auth.read_token()
        out, _ = exchange(srv, [req(1, "object.create", _token=token, objects=[
            {"type": "cube", "name": "InstalledApply", "dimensions": [1, 1, 1]}])])
        self.assertTrue(out[0]["ok"], out[0])
        out, _ = exchange(srv, [req(2, "object.transform", _token=token, name="InstalledApply", scale=2)])
        out, _ = exchange(srv, [req(3, "object.apply_transform", _token=token, name="InstalledApply")])
        rid = out[0]["result"]["request_id"]
        self.assertEqual(bpy.ops.bsa.request_confirm(request_id=rid), {"FINISHED"})
        out, _ = exchange(srv, [req(4, "request.status", _token=token, request_id=rid)])
        self.assertEqual(out[0]["result"]["status"], "executed")
        self.assertEqual(list(bpy.data.objects["InstalledApply"].scale), [1.0, 1.0, 1.0])
        self.assertEqual([round(d, 6) for d in bpy.data.objects["InstalledApply"].dimensions], [2.0, 2.0, 2.0])
        bpy.data.objects.remove(bpy.data.objects["InstalledApply"])
