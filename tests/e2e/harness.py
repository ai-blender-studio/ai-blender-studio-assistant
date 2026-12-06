# SPDX-License-Identifier: GPL-3.0-or-later
"""A throwaway `blender --background` serving the add-on from this repo: factory settings, a temporary user
folder, a temporary password file and a free port. Never the user's Blender, files or password."""

import os
import socket
import subprocess
import tempfile
from pathlib import Path

from mcp.client.stdio import StdioServerParameters

BLENDER = os.environ.get("BLENDER_BIN")
REQUIRED = os.environ.get("REQUIRE_E2E") == "1"
HERE = Path(__file__).resolve().parent


class ThrowawayBlender:
    """Start with start(extra_env); stop() ends it (Blender stops serving when the stop file appears)."""

    def __init__(self, folder, extra_env=None):
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        self.stop_file = Path(folder) / "stop"
        self.env = {**os.environ, "BLENDER_USER_RESOURCES": str(folder), "BSA_PORT": str(port),
                    "BSA_STOP_FILE": str(self.stop_file), "BSA_TOKEN_FILE": str(Path(folder) / "token"),
                    **(extra_env or {})}
        self.output = []
        self.process = subprocess.Popen(
            [BLENDER, "--background", "--factory-startup", "--python-exit-code", "1",
             "--python", str(HERE / "blender_serve.py")],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in self.process.stdout:
            self.output.append(line)
            if line.startswith("BSA_READY"):
                return
        raise RuntimeError("Blender exited before it started serving:\n" + "".join(self.output[-30:]))

    def mcp_params(self, python):
        return StdioServerParameters(command=python, args=["-m", "blender_studio_assistant_mcp.server"], env=self.env)

    def stop(self):
        """Ask Blender to stop and wait; returns its exit code (the rest of its output is in self.output)."""
        if self.process.poll() is None:
            self.stop_file.touch()
            try:
                rest, _ = self.process.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                self.process.kill()
                rest, _ = self.process.communicate()
            self.output.append(rest or "")
        return self.process.returncode


def require_blender(test_case_or_class):
    """Skip without BLENDER_BIN, except when REQUIRE_E2E=1 (CI): then it is a failure, never a skip."""
    if BLENDER:
        return
    import unittest
    if REQUIRED:
        raise AssertionError("REQUIRE_E2E=1 but BLENDER_BIN is not set")
    raise unittest.SkipTest("set BLENDER_BIN to run the end-to-end tests")


def temporary_folder(prefix):
    return tempfile.TemporaryDirectory(prefix=prefix)
