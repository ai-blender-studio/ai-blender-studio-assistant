# SPDX-License-Identifier: GPL-3.0-or-later
"""MCP server tests with an in-memory MCP client and a fake add-on socket. No Blender needed.

    cd mcp_server
    .venv\\Scripts\\python -m unittest discover -s ..\\tests\\mcp -v
"""

import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from mcp.client import Client

from blender_studio_assistant_mcp import connection, server

TOKEN = "fake-shared-password-for-tests-0123456789"

# The add-on's auth module is standard library only, so the path rule can be compared with the server's.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "addon" / "blender_studio_assistant"))
import auth as addon_auth  # noqa: E402


class FakeAddon:
    """Checks the token, records requests and answers from a table: cmd -> (ok, payload) or a list of them."""

    def __init__(self, replies, token=TOKEN):
        self.replies = {k: (list(v) if isinstance(v, list) else v) for k, v in replies.items()}
        self.token = token
        self.requests = []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn, conn.makefile("rb") as reader:
                req = json.loads(reader.readline())
                self.requests.append(req)
                if req.get("token") != self.token:
                    ok, payload = False, {"type": "AuthError", "message": "missing or wrong shared password"}
                else:
                    entry = self.replies[req["cmd"]]
                    ok, payload = entry.pop(0) if isinstance(entry, list) else entry
                msg = {"id": req["id"], "ok": ok, ("result" if ok else "error"): payload}
                conn.sendall((json.dumps(msg) + "\n").encode())

    def cmds(self):
        return [r["cmd"] for r in self.requests]

    def close(self):
        self.sock.close()


class MCPTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.token_file = Path(tmp.name) / "token"
        self.token_file.write_text(TOKEN + "\n")
        for attr, value in (("token_file", self.token_file),):
            patcher = mock.patch.object(server.blender, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        poll = mock.patch.object(server, "POLL_SECONDS", 0.01)
        poll.start()
        self.addCleanup(poll.stop)
        self.outputs = []  # every text the client received, to check the token never leaks

    def use_addon(self, replies, token=TOKEN):
        addon = FakeAddon(replies, token)
        self.addCleanup(addon.close)
        patcher = mock.patch.object(server.blender, "port", addon.port)
        patcher.start()
        self.addCleanup(patcher.stop)
        return addon

    async def call(self, tool, args=None):
        async with Client(server.mcp) as c:
            r = await c.call_tool(tool, args or {})
        self.outputs.append(json.dumps(r.structured_content) + " ".join(getattr(b, "text", "") for b in r.content))
        return r

    def tearDown(self):
        for text in self.outputs:
            self.assertNotIn(TOKEN, text)


class TestTools(MCPTestCase):
    async def test_tools_and_annotations(self):
        async with Client(server.mcp) as c:
            tools = {t.name: t.annotations for t in (await c.list_tools()).tools}
        self.assertEqual(set(tools), {"ping", "inspect_scene", "create_objects", "transform_object",
                                      "apply_transform", "get_object", "select_objects", "rename_object",
                                      "duplicate_object", "delete_objects", "create_collection", "rename_collection",
                                      "move_to_collection", "create_material", "update_material", "assign_material",
                                      "create_camera", "set_camera", "frame_camera", "create_light", "update_light",
                                      "create_three_point_lighting"})
        for name in ("ping", "inspect_scene", "get_object"):
            self.assertTrue(tools[name].read_only_hint, name)
        for name in ("create_objects", "duplicate_object", "create_collection", "select_objects", "create_material",
                     "create_camera", "create_light", "create_three_point_lighting"):
            self.assertFalse(tools[name].destructive_hint, name)
        for name in ("transform_object", "apply_transform", "rename_object", "delete_objects", "rename_collection",
                     "move_to_collection", "update_material", "assign_material", "set_camera", "frame_camera",
                     "update_light"):
            self.assertTrue(tools[name].destructive_hint, name)
        self.assertFalse(tools["select_objects"].read_only_hint)

    async def test_ping_returns_structured_result(self):
        pong = {"pong": True, "protocol": 2, "addon_version": "0.1.0", "blender_version": "5.3.0", "background": False}
        addon = self.use_addon({"ping": (True, pong)})
        r = await self.call("ping")
        self.assertFalse(r.is_error)
        self.assertEqual(r.structured_content, {**pong, "mcp_server_version": server.__version__})
        self.assertEqual(addon.requests[0]["token"], TOKEN)

    async def test_inspect_scene_forwards_params(self):
        addon = self.use_addon({"scene.inspect": (True, {"scene": "Scene"})})
        r = await self.call("inspect_scene", {"include_objects": False, "limit": 5})
        self.assertFalse(r.is_error)
        self.assertEqual(addon.requests[0]["params"], {"scene": None, "include_objects": False, "limit": 5})

    async def test_create_objects_forwards_only_given_fields(self):
        addon = self.use_addon({"object.create": (True, {"created": []})})
        r = await self.call("create_objects", {"objects": [
            {"type": "cylinder", "name": "Bottle", "dimensions": [0.05, 0.05, 0.15]}, {"type": "plane"}]})
        self.assertFalse(r.is_error, r.content)
        self.assertEqual(addon.requests[0]["params"], {"objects": [
            {"type": "cylinder", "name": "Bottle", "dimensions": [0.05, 0.05, 0.15]}, {"type": "plane"}]})

    async def test_create_objects_schema_rejects_bad_input_before_blender(self):
        addon = self.use_addon({})
        for objects in ([], [{"type": "torus"}], [{"type": "cube", "dimensions": [1, 1]}],
                        [{"type": "cube", "color": "red"}], [{"type": "cube"}] * 51,
                        [{"type": "cylinder", "segments": 2}]):
            with self.subTest(objects=str(objects)[:50]):
                r = await self.call("create_objects", {"objects": objects})
                self.assertTrue(r.is_error)
        self.assertEqual(addon.requests, [])

    async def test_transform_object(self):
        addon = self.use_addon({"object.transform": (True, {"object": {}})})
        await self.call("transform_object", {"name": "Bottle", "location": [0.2, 0, 0], "mode": "relative"})
        await self.call("transform_object", {"name": "Bottle", "scale": 2})
        await self.call("transform_object", {"name": "Bottle", "scale": [1, 2, 3]})
        params = [r["params"] for r in addon.requests]
        self.assertEqual(params[0], {"name": "Bottle", "location": [0.2, 0, 0], "rotation_deg": None, "scale": None,
                                     "mode": "relative"})
        self.assertEqual(params[1]["scale"], 2)
        self.assertEqual(params[2]["scale"], [1, 2, 3])
        r = await self.call("transform_object", {"name": "Bottle", "location": [0, 0, 0], "mode": "add"})
        self.assertTrue(r.is_error)
        self.assertEqual(len(addon.requests), 3)

    async def test_get_and_select(self):
        addon = self.use_addon({"object.get": (True, {"name": "Cube"}),
                                "object.select": (True, {"selected": ["Cube"], "active": "Cube"})})
        r = await self.call("get_object", {"name": "Cube"})
        self.assertEqual(r.structured_content, {"name": "Cube"})
        await self.call("select_objects", {"names": ["Cube"], "active": "Cube"})
        self.assertEqual(addon.requests[1]["params"], {"names": ["Cube"], "active": "Cube", "mode": "replace"})


class TestApplyTransform(MCPTestCase):
    WAITING = {"status": "awaiting_confirmation", "request_id": "r1", "summary": "Apply scale of 'Bottle'",
               "preview": {}}

    async def test_waits_for_confirmation_then_returns_result(self):
        addon = self.use_addon({
            "object.apply_transform": (True, self.WAITING),
            "request.status": [(True, {"status": "awaiting_confirmation"}), (True, {"status": "awaiting_confirmation"}),
                               (True, {"status": "executed", "result": {"undo_step": True}})],
        })
        r = await self.call("apply_transform", {"name": "Bottle", "wait_seconds": 5})
        self.assertEqual(r.structured_content["status"], "executed")
        self.assertEqual(addon.cmds(), ["object.apply_transform", "request.status", "request.status", "request.status"])
        self.assertNotIn("request.confirm", addon.cmds())
        self.assertEqual(addon.requests[0]["params"]["expires_in"], 5 + server.REQUEST_GRACE_SECONDS)

    async def test_default_wait_stays_below_common_client_limits(self):
        addon = self.use_addon({"object.apply_transform": (True, {"status": "no_change", "summary": "x"})})
        await self.call("apply_transform", {"name": "Bottle"})
        self.assertEqual(addon.requests[0]["params"]["expires_in"], 45 + server.REQUEST_GRACE_SECONDS)

    async def test_cancelled_in_blender(self):
        self.use_addon({"object.apply_transform": (True, self.WAITING),
                        "request.status": [(True, {"status": "cancelled"})]})
        r = await self.call("apply_transform", {"name": "Bottle", "wait_seconds": 5})
        self.assertEqual(r.structured_content["status"], "cancelled")

    async def test_nobody_confirms_then_cancelled(self):
        addon = self.use_addon({"object.apply_transform": (True, self.WAITING),
                                "request.status": (True, {"status": "awaiting_confirmation"}),
                                "request.cancel": (True, {"status": "cancelled"})})
        r = await self.call("apply_transform", {"name": "Bottle", "wait_seconds": 0})
        self.assertEqual(r.structured_content["status"], "not_confirmed")
        self.assertIn("nothing changed", r.structured_content["message"])
        self.assertEqual(addon.cmds()[-1], "request.cancel")

    async def test_no_change_passes_through(self):
        addon = self.use_addon({"object.apply_transform": (True, {"status": "no_change", "summary": "already"})})
        r = await self.call("apply_transform", {"name": "Bottle"})
        self.assertEqual(r.structured_content["status"], "no_change")
        self.assertEqual(addon.cmds(), ["object.apply_transform"])


class TestManagementTools(MCPTestCase):
    async def test_forwarding(self):
        addon = self.use_addon({c: (True, {}) for c in ("object.rename", "object.duplicate", "collection.create",
                                                         "collection.rename", "collection.move_objects")})
        calls = [
            ("rename_object", {"name": "A", "new_name": "B"}, {"name": "A", "new_name": "B"}),
            ("duplicate_object", {"name": "A", "offset": [0.3, 0, 0]},
             {"name": "A", "new_name": None, "linked": False, "offset": [0.3, 0, 0], "collection": None}),
            ("create_collection", {"name": "Product"}, {"name": "Product", "parent": None}),
            ("rename_collection", {"name": "Product", "new_name": "Products"}, {"name": "Product", "new_name": "Products"}),
            ("move_to_collection", {"names": ["A"], "collection": "Products"},
             {"names": ["A"], "collection": "Products", "mode": "move"}),
        ]
        for tool, args, _ in calls:
            r = await self.call(tool, args)
            self.assertFalse(r.is_error, (tool, r.content))
        self.assertEqual([q["params"] for q in addon.requests], [expected for _, _, expected in calls])

    async def test_schema_rejects_before_blender(self):
        addon = self.use_addon({})
        for tool, args in (("rename_object", {"name": "A", "new_name": ""}),
                           ("delete_objects", {"names": []}),
                           ("delete_objects", {"names": [f"x{i}" for i in range(101)]}),
                           ("move_to_collection", {"names": ["A"], "collection": "C", "mode": "copy"}),
                           ("duplicate_object", {"name": "A", "offset": [1, 2]})):
            with self.subTest(tool=tool):
                self.assertTrue((await self.call(tool, args)).is_error)
        self.assertEqual(addon.requests, [])

    async def test_delete_waits_for_confirmation(self):
        addon = self.use_addon({
            "object.delete": (True, {"status": "awaiting_confirmation", "request_id": "d1", "summary": "Delete 2",
                                     "preview": {}}),
            "request.status": [(True, {"status": "awaiting_confirmation"}),
                               (True, {"status": "executed", "result": {"deleted": ["A", "B"]}})],
        })
        r = await self.call("delete_objects", {"names": ["A", "B"], "wait_seconds": 5})
        self.assertEqual(r.structured_content["status"], "executed")
        self.assertEqual(addon.requests[0]["params"], {"names": ["A", "B"], "expires_in": 5 + server.REQUEST_GRACE_SECONDS})
        self.assertNotIn("request.confirm", addon.cmds())

    async def test_delete_refused_by_guard_reaches_the_client(self):
        err = {"type": "CommandError", "message": "refused: add-ons that run arbitrary Python for AI clients are enabled"}
        self.use_addon({"object.delete": (False, err)})
        r = await self.call("delete_objects", {"names": ["A"]})
        self.assertTrue(r.is_error)
        self.assertIn("refused: add-ons that run arbitrary Python", r.content[0].text)


class TestMaterialTools(MCPTestCase):
    async def test_forwarding(self):
        addon = self.use_addon({c: (True, {}) for c in ("material.create", "material.update", "material.assign")})
        calls = [
            ("create_material", {"name": "Red", "base_color": "#FF0000", "roughness": 0.4},
             {"name": "Red", "base_color": "#FF0000", "metallic": None, "roughness": 0.4, "alpha": None}),
            ("create_material", {"name": "Grey", "base_color": [0.5, 0.5, 0.5]},
             {"name": "Grey", "base_color": [0.5, 0.5, 0.5], "metallic": None, "roughness": None, "alpha": None}),
            ("update_material", {"name": "Red", "alpha": 0.5},
             {"name": "Red", "base_color": None, "metallic": None, "roughness": None, "alpha": 0.5,
              "allow_shared": False}),
            ("assign_material", {"material": "Red", "objects": ["A", "B"]},
             {"material": "Red", "objects": ["A", "B"], "mode": "add", "slot": None, "allow_shared": False}),
            ("assign_material", {"material": "Red", "objects": ["A"], "mode": "replace_slot", "slot": 1},
             {"material": "Red", "objects": ["A"], "mode": "replace_slot", "slot": 1, "allow_shared": False}),
        ]
        for tool, args, _ in calls:
            r = await self.call(tool, args)
            self.assertFalse(r.is_error, (tool, r.content))
        self.assertEqual([q["params"] for q in addon.requests], [expected for _, _, expected in calls])

    async def test_schema_rejects_before_blender(self):
        addon = self.use_addon({})
        for tool, args in (("create_material", {"name": "X", "base_color": "#GG0000"}),
                           ("create_material", {"name": "X", "base_color": "red"}),
                           ("create_material", {"name": "X", "base_color": [1, 2, 0]}),
                           ("create_material", {"name": "X", "base_color": [1, 0]}),
                           ("create_material", {"name": "X", "roughness": 1.5}),
                           ("create_material", {"name": ""}),
                           ("update_material", {"name": "X", "alpha": -0.1}),
                           ("assign_material", {"material": "X", "objects": []}),
                           ("assign_material", {"material": "X", "objects": ["A"], "mode": "swap"}),
                           ("assign_material", {"material": "X", "objects": ["A"], "slot": -1})):
            with self.subTest(tool=tool, args=args):
                self.assertTrue((await self.call(tool, args)).is_error)
        self.assertEqual(addon.requests, [])


class TestCameraAndLightTools(MCPTestCase):
    async def test_forwarding(self):
        addon = self.use_addon({c: (True, {}) for c in ("camera.create", "camera.set", "camera.frame", "light.create",
                                                         "light.update", "light.three_point")})
        calls = [
            ("create_camera", {"name": "Cam", "lens_mm": 85},
             {"name": "Cam", "type": "perspective", "lens_mm": 85, "ortho_scale": None, "location": None,
              "rotation_deg": None, "collection": None, "make_scene_camera": None}),
            ("set_camera", {"type": "orthographic", "ortho_scale": 2},
             {"name": None, "type": "orthographic", "lens_mm": None, "ortho_scale": 2, "sensor_width_mm": None,
              "clip_start": None, "clip_end": None, "make_scene_camera": False, "allow_shared": False}),
            ("frame_camera", {"objects": ["Bottle"], "view": "hero", "lens_mm": 85},
             {"objects": ["Bottle"], "camera": None, "view": "hero", "margin": 0.1, "lens_mm": 85,
              "allow_shared": False}),
            ("create_light", {"name": "Spot", "type": "spot", "power": 500, "color": "#FFE0C0", "target": "Bottle",
                              "spot_size_deg": 30},
             {"name": "Spot", "type": "spot", "power": 500, "color": "#FFE0C0", "location": None,
              "rotation_deg": None, "target": "Bottle", "size": None, "size_y": None, "shape": None,
              "spot_size_deg": 30, "spot_blend": None, "angle_deg": None, "collection": None}),
            ("update_light", {"name": "Spot", "power": 50},
             {"name": "Spot", "power": 50, "color": None, "size": None, "size_y": None, "shape": None,
              "spot_size_deg": None, "spot_blend": None, "angle_deg": None, "rotation_deg": None, "target": None,
              "allow_shared": False}),
            ("create_three_point_lighting", {"objects": ["Bottle"]},
             {"objects": ["Bottle"], "camera": None, "key_side": "left", "intensity": 1.0, "name_prefix": "",
              "collection": None}),
        ]
        for tool, args, _ in calls:
            r = await self.call(tool, args)
            self.assertFalse(r.is_error, (tool, r.content))
        self.assertEqual([q["params"] for q in addon.requests], [expected for _, _, expected in calls])

    async def test_schema_rejects_before_blender(self):
        addon = self.use_addon({})
        for tool, args in (("create_camera", {"name": "C", "type": "fisheye"}),
                           ("create_camera", {"name": "C", "lens_mm": 0.5}),
                           ("set_camera", {"clip_start": 0}),
                           ("frame_camera", {"objects": ["A"], "view": "back"}),
                           ("frame_camera", {"objects": ["A"], "margin": 0.5}),
                           ("frame_camera", {"objects": []}),
                           ("create_light", {"name": "L", "type": "laser"}),
                           ("create_light", {"name": "L", "power": -1}),
                           ("create_light", {"name": "L", "color": "orange"}),
                           ("create_light", {"name": "L", "spot_size_deg": 200}),
                           ("update_light", {"name": "L", "shape": "triangle"}),
                           ("create_three_point_lighting", {"objects": ["A"], "key_side": "top"}),
                           ("create_three_point_lighting", {"objects": ["A"], "intensity": 0})):
            with self.subTest(tool=tool, args=args):
                self.assertTrue((await self.call(tool, args)).is_error)
        self.assertEqual(addon.requests, [])


class TestErrorsAndPassword(MCPTestCase):
    async def test_addon_error_reaches_the_client(self):
        err = {"type": "CommandError", "message": "no object named 'Nope' in scene 'Scene'"}
        self.use_addon({"object.get": (False, err)})
        r = await self.call("get_object", {"name": "Nope"})
        self.assertTrue(r.is_error)
        self.assertIn("CommandError: no object named 'Nope'", r.content[0].text)

    async def test_blender_not_running(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            free_port = s.getsockname()[1]
        with mock.patch.object(server.blender, "port", free_port):
            r = await self.call("ping")
        self.assertTrue(r.is_error)
        self.assertIn("not listening", r.content[0].text)

    async def test_wrong_password_explains_where_the_file_is(self):
        self.use_addon({"ping": (True, {})}, token="a-different-password")
        r = await self.call("ping")
        self.assertTrue(r.is_error)
        self.assertIn("AuthError", r.content[0].text)
        self.assertIn(str(self.token_file), r.content[0].text)

    async def test_missing_password_file(self):
        addon = self.use_addon({"ping": (True, {})})
        self.token_file.unlink()
        r = await self.call("ping")
        self.assertTrue(r.is_error)
        self.assertIn("Shared password file not found", r.content[0].text)
        self.assertEqual(addon.requests, [])  # nothing was sent

    async def test_password_is_read_fresh_for_each_request(self):
        addon = self.use_addon({"ping": [(True, {}), (True, {})]})
        await self.call("ping")
        self.token_file.write_text("regenerated-password\n")
        addon.token = "regenerated-password"
        r = await self.call("ping")
        self.assertFalse(r.is_error)
        self.assertEqual([q["token"] for q in addon.requests], [TOKEN, "regenerated-password"])


class TestTokenPathMatchesAddon(unittest.TestCase):
    def test_same_location_rule(self):
        for env in ({"BSA_TOKEN_FILE": str(Path(tempfile.gettempdir()) / "x" / "token")}, {}):
            clean = {k: v for k, v in os.environ.items() if k != "BSA_TOKEN_FILE"}
            with self.subTest(env=env), mock.patch.dict(os.environ, {**clean, **env}, clear=True):
                self.assertEqual(connection.default_token_path(), addon_auth.token_path())


if __name__ == "__main__":
    unittest.main()
