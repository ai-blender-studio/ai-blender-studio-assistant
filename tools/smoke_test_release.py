# SPDX-License-Identifier: GPL-3.0-or-later
"""Install the release files the way users get them, in clean, separate places, and use them.

- The extension zip goes into a new, empty Blender profile (BLENDER_USER_RESOURCES), installed and enabled by
  Blender's own `extension install-file`.
- The MCP server wheel goes into a new, empty virtual environment (uv). By default uv installs offline, from its
  cache only; pass --online to allow downloads.
- A fresh Blender with that profile (not factory settings: it must load the installed add-on) serves the installed
  add-on, and an MCP client talks to it through the installed `blender-studio-assistant-mcp` command.

Nothing touches your Blender, your preferences or the real shared password (a temporary one is used), and every
temporary folder is removed at the end. Run it with the project's environment, which has the MCP SDK for the client:

    mcp_server/.venv/Scripts/python tools/smoke_test_release.py --dist dist BLENDER [BLENDER ...]
"""

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

SERVE = """
import importlib, json, os, sys, time
from pathlib import Path
import bpy
MODULE = "bl_ext.user_default.blender_studio_assistant"
package = importlib.import_module(MODULE)
server = importlib.import_module(MODULE + ".server")
print("BSA_INSTALLED " + json.dumps({"enabled": MODULE in bpy.context.preferences.addons, "file": package.__file__,
      "operators": hasattr(bpy.ops.bsa, "server_start")}), flush=True)
srv = server.Server(port=int(os.environ["BSA_PORT"]))  # timers do not run in --background: pump below
srv.start()
print("BSA_READY", flush=True)
stop, deadline = Path(os.environ["BSA_STOP_FILE"]), time.monotonic() + 120
while not stop.exists() and time.monotonic() < deadline:
    srv.pump()
    time.sleep(0.01)
srv.stop()
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def install_wheel(wheel, folder, online):
    venv = folder / "venv"
    subprocess.run(["uv", "venv", "--quiet", str(venv)], check=True)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    cmd = ["uv", "pip", "install", "--quiet", "--python", str(python), str(wheel)]
    subprocess.run(cmd if online else cmd + ["--offline"], check=True)
    command = venv / ("Scripts/blender-studio-assistant-mcp.exe" if os.name == "nt" else "bin/blender-studio-assistant-mcp")
    if not command.exists():
        raise SystemExit(f"the wheel did not install the command {command.name}")
    return command


async def use_tools(command, env):
    async with Client(StdioServerParameters(command=str(command), args=[], env=env)) as client:
        tools = sorted(t.name for t in (await client.list_tools()).tools)
        ping = (await client.call_tool("ping", {})).structured_content
        made = await client.call_tool("create_objects", {"objects": [
            {"type": "cube", "name": "Smoke Cube", "dimensions": [0.1, 0.2, 0.3], "location": [0, 0, 0.15]}]})
        got = (await client.call_tool("get_object", {"name": "Smoke Cube"})).structured_content
        delete = (await client.call_tool("delete_objects", {"names": ["Smoke Cube"], "wait_seconds": 1})).structured_content
        scene = (await client.call_tool("inspect_scene", {"include_objects": False})).structured_content
    return {"tools": len(tools), "ping": ping, "created": not made.is_error, "dimensions": got["dimensions"],
            "delete_status": delete["status"], "object_count": scene["object_count"]}


def check(blender, zip_path, command):
    with tempfile.TemporaryDirectory(prefix="bsa-release-") as folder:
        profile = Path(folder)
        env = {**os.environ, "BLENDER_USER_RESOURCES": str(profile), "BSA_TOKEN_FILE": str(profile / "token"),
               "BSA_PORT": str(free_port()), "BSA_STOP_FILE": str(profile / "stop")}
        subprocess.run([blender, "--factory-startup", "--command", "extension", "install-file", "-r", "user_default",
                        "-e", str(zip_path)], env=env, check=True, capture_output=True)
        script = profile / "serve.py"
        script.write_text(SERVE, "utf-8")
        proc = subprocess.Popen([blender, "--background", "--python-exit-code", "1", "--python", str(script)], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        installed, lines = None, []
        try:
            for line in proc.stdout:
                lines.append(line)
                if line.startswith("BSA_INSTALLED "):
                    installed = json.loads(line.split(" ", 1)[1])
                if line.startswith("BSA_READY"):
                    break
            else:
                raise SystemExit("Blender did not start serving:\n" + "".join(lines[-20:]))
            result = asyncio.run(use_tools(command, env))
        finally:
            (profile / "stop").touch()
            proc.communicate(timeout=60)
        result["installed"] = installed
        result["installed_in_profile"] = Path(installed["file"]).resolve().is_relative_to(profile.resolve())
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", required=True, type=Path)
    parser.add_argument("--online", action="store_true", help="let uv download the MCP SDK if it is not cached")
    parser.add_argument("blender", nargs="+")
    args = parser.parse_args()
    zip_path = next(args.dist.glob("blender_studio_assistant-*.zip"))
    wheel = next(args.dist.glob("blender_studio_assistant_mcp-*.whl"))
    version = zip_path.stem.rsplit("-", 1)[1]
    failures = 0
    with tempfile.TemporaryDirectory(prefix="bsa-release-venv-") as venv_folder:
        command = install_wheel(wheel, Path(venv_folder), args.online)
        for blender in args.blender:
            r = check(blender, zip_path, command)
            ok = (r["installed"]["enabled"] and r["installed"]["operators"] and r["installed_in_profile"]
                  and r["tools"] == 22 and r["ping"]["protocol"] == 2 and r["ping"]["addon_version"] == version
                  and r["ping"]["mcp_server_version"] == version and r["created"]
                  and r["dimensions"] == [0.1, 0.2, 0.3] and r["delete_status"] == "not_confirmed"
                  and r["object_count"] == 4)
            failures += not ok
            print(f"{'OK  ' if ok else 'FAIL'} Blender {r['ping'].get('blender_version')}: add-on {r['ping'].get('addon_version')} "
                  f"installed in the clean profile and enabled={r['installed']['enabled']}, MCP server "
                  f"{r['ping'].get('mcp_server_version')} from the wheel, protocol {r['ping'].get('protocol')}, "
                  f"{r['tools']} tools, cube {r['dimensions']}, unconfirmed delete -> {r['delete_status']}, "
                  f"{r['object_count']} objects")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
