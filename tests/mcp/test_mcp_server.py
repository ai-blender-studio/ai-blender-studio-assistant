# SPDX-License-Identifier: GPL-3.0-or-later
"""MCP server tests with an in-memory MCP client and a fake add-on socket. No Blender needed.

    cd mcp_server
    .venv\\Scripts\\python -m unittest discover -s ..\\tests\\mcp -v
"""

import json
import socket
import threading
import unittest
from unittest import mock

from mcp.client import Client

from blender_studio_assistant_mcp import server


class FakeAddon:
    """Answers each request line from a cmd -> (ok, payload) table, the way the real add-on does."""

    def __init__(self, replies):
        self.replies = replies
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
                ok, payload = self.replies[req["cmd"]]
                msg = {"id": req["id"], "ok": ok, ("result" if ok else "error"): payload}
                conn.sendall((json.dumps(msg) + "\n").encode())

    def close(self):
        self.sock.close()


class TestMCPServer(unittest.IsolatedAsyncioTestCase):
    def use_addon(self, replies):
        addon = FakeAddon(replies)
        self.addCleanup(addon.close)
        patcher = mock.patch.object(server.blender, "port", addon.port)
        patcher.start()
        self.addCleanup(patcher.stop)
        return addon

    async def test_tools_are_listed_read_only(self):
        async with Client(server.mcp) as c:
            tools = {t.name: t for t in (await c.list_tools()).tools}
        self.assertEqual(set(tools), {"ping", "inspect_scene"})
        for t in tools.values():
            self.assertTrue(t.annotations.read_only_hint, t.name)
            self.assertFalse(t.annotations.destructive_hint, t.name)

    async def test_ping_returns_structured_result(self):
        pong = {"pong": True, "protocol": 1, "blender_version": "5.3.0", "background": False}
        self.use_addon({"ping": (True, pong)})
        async with Client(server.mcp) as c:
            r = await c.call_tool("ping", {})
        self.assertFalse(r.is_error)
        self.assertEqual(r.structured_content, {**pong, "mcp_server_version": server.__version__})

    async def test_inspect_scene_forwards_params(self):
        addon = self.use_addon({"scene.inspect": (True, {"scene": "Scene"})})
        async with Client(server.mcp) as c:
            r = await c.call_tool("inspect_scene", {"include_objects": False, "limit": 5})
        self.assertFalse(r.is_error)
        self.assertEqual(addon.requests[0]["params"], {"scene": None, "include_objects": False, "limit": 5})

    async def test_addon_error_reaches_the_client(self):
        err = {"type": "CommandError", "message": "no scene named 'Nope'; scenes: ['Scene']"}
        self.use_addon({"scene.inspect": (False, err)})
        async with Client(server.mcp) as c:
            r = await c.call_tool("inspect_scene", {"scene": "Nope"})
        self.assertTrue(r.is_error)
        self.assertIn("CommandError: no scene named 'Nope'", r.content[0].text)

    async def test_blender_not_running(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            free_port = s.getsockname()[1]  # closed again before the call, so nothing listens
        with mock.patch.object(server.blender, "port", free_port):
            async with Client(server.mcp) as c:
                r = await c.call_tool("ping", {})
        self.assertTrue(r.is_error)
        self.assertIn("not listening", r.content[0].text)


if __name__ == "__main__":
    unittest.main()
