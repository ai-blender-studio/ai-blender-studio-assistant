# SPDX-License-Identifier: GPL-3.0-or-later
"""End to end: MCP client -> MCP server (stdio) -> TCP -> add-on in a real, throwaway Blender
(factory settings, temporary user folder, a free port). Skipped unless BLENDER_BIN is set.

    cd mcp_server
    $env:BLENDER_BIN = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
    .venv\\Scripts\\python -m unittest discover -s ..\\tests\\e2e -v
"""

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
HERE = Path(__file__).resolve().parent


@unittest.skipUnless(BLENDER, "set BLENDER_BIN to run the end-to-end test")
class TestEndToEnd(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="bsa-e2e-")
        self.addCleanup(tmp.cleanup)
        with socket.create_server(("127.0.0.1", 0)) as s:
            self.port = s.getsockname()[1]
        self.stop_file = Path(tmp.name) / "stop"
        env = {**os.environ, "BLENDER_USER_RESOURCES": tmp.name,
               "BSA_PORT": str(self.port), "BSA_STOP_FILE": str(self.stop_file)}
        self.blender = subprocess.Popen(
            [BLENDER, "--background", "--factory-startup", "--python-exit-code", "1",
             "--python", str(HERE / "blender_serve.py")],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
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

    async def test_tools_reach_real_blender(self):
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "blender_studio_assistant_mcp.server"],
            env={**os.environ, "BSA_PORT": str(self.port)})
        async with Client(params) as c:
            ping = await c.call_tool("ping", {})
            insp = await c.call_tool("inspect_scene", {"limit": 2})
            bad = await c.call_tool("inspect_scene", {"scene": "Nope"})

        self.assertFalse(ping.is_error, ping.content)
        self.assertTrue(ping.structured_content["pong"])
        self.assertEqual(ping.structured_content["protocol"], 1)
        self.assertFalse(insp.is_error, insp.content)
        self.assertEqual(insp.structured_content["object_count"], 3)
        self.assertEqual(len(insp.structured_content["objects"]), 2)
        self.assertTrue(bad.is_error)
        self.assertIn("no scene named 'Nope'", bad.content[0].text)
        self.assertEqual(self.stop_blender(), 0)


if __name__ == "__main__":
    unittest.main()
