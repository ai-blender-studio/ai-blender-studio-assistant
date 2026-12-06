# SPDX-License-Identifier: GPL-3.0-or-later
"""MCP server: one tool per add-on command. Each tool forwards to Blender; add-on errors become ToolError
so the AI client sees the real message instead of a generic failure."""

from importlib.metadata import version
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .connection import BlenderConnection, BlenderError

__version__ = version("blender-studio-assistant-mcp")
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

mcp = MCPServer(
    "blender-studio",
    version=__version__,
    instructions="Typed tools for a running Blender with the AI Blender Studio Assistant add-on. "
    "Call ping first if a tool says Blender is not reachable.",
)
blender = BlenderConnection.from_env()


def _call(cmd, **params):
    try:
        return blender.request(cmd, params)
    except BlenderError as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(annotations=READ_ONLY)
def ping() -> dict[str, Any]:
    """Check that Blender is reachable. Returns the Blender, add-on, protocol and MCP server versions
    (include them in bug reports)."""
    return {**_call("ping"), "mcp_server_version": __version__}


@mcp.tool(annotations=READ_ONLY)
def inspect_scene(scene: str | None = None, include_objects: bool = True, limit: int = 200) -> dict[str, Any]:
    """Overview of a Blender scene: frame range, units, render engine, active camera, collection tree,
    object counts by type and, unless include_objects is false, up to `limit` object summaries
    (transform, dimensions, collections, materials, visibility). `scene` defaults to the current scene."""
    return _call("scene.inspect", scene=scene, include_objects=include_objects, limit=limit)


def main():
    mcp.run()


if __name__ == "__main__":
    main()
