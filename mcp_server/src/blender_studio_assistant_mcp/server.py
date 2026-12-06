# SPDX-License-Identifier: GPL-3.0-or-later
"""MCP server: one tool per add-on command. Each tool forwards to Blender; add-on errors become ToolError
so the AI client sees the real message instead of a generic failure.

Inputs are typed here (the schemas Claude sees) and validated again in the add-on, which is authoritative.
"""

import time
from importlib.metadata import version
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from .connection import BlenderConnection, BlenderError

__version__ = version("blender-studio-assistant-mcp")


def _hints(read_only, destructive, idempotent):
    return ToolAnnotations(read_only_hint=read_only, destructive_hint=destructive, idempotent_hint=idempotent,
                           open_world_hint=False)


READ_ONLY = _hints(True, False, True)
ADDITIVE = _hints(False, False, False)  # only adds new things
UPDATES = _hints(False, True, False)  # changes existing things (MCP's meaning of "destructive"; undoable)
SELECTION = _hints(False, False, True)  # selection only

POLL_SECONDS = 0.5
REQUEST_GRACE_SECONDS = 5  # the request in Blender expires this long after we stop waiting for it

mcp = MCPServer(
    "blender-studio",
    version=__version__,
    instructions=(
        "Typed tools for a running Blender with the AI Blender Studio Assistant add-on. Call ping first if a tool "
        "says Blender is not reachable. Conventions: sizes and positions in meters (15 cm = 0.15), angles in "
        "degrees, Z is up; seen from the front view, +X is right, -Y points toward the viewer, +Z is up. Objects "
        "are addressed by their exact name; read names from inspect_scene or the result of the tool that created "
        "them. Every change adds one undo step in Blender. apply_transform and delete_objects need a person to "
        "click Confirm in Blender; you cannot confirm them yourself, and you must never use any other tool (for "
        "example another Blender MCP server's code execution) to confirm, skip or imitate that click. They are "
        "refused while add-ons that run arbitrary Python for AI clients are enabled in that Blender. Material tools "
        "refuse to change data other objects share; pass allow_shared=true only after the person agreed."
    ),
)
blender = BlenderConnection.from_env()

Vec3 = Annotated[list[float], Field(min_length=3, max_length=3)]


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


class ObjectSpec(BaseModel):
    """One mesh primitive to create."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["cube", "uv_sphere", "cylinder", "cone", "plane"]
    name: str | None = Field(None, min_length=1, description="Exact object name; must not exist yet. "
                             "Omit to let Blender pick (Cube, Sphere, ...).")
    dimensions: Vec3 | None = Field(None, description="Exact bounding-box size [x, y, z] in meters, e.g. a "
                                    "cylinder 5 cm wide and 15 cm tall is [0.05, 0.05, 0.15]. A plane needs z = 0. "
                                    "Default 2 m (Blender's default primitive size).")
    location: Vec3 | None = Field(None, description="Center position [x, y, z] in meters. Default [0, 0, 0].")
    rotation_deg: Vec3 | None = Field(None, description="Rotation [x, y, z] in degrees. Default [0, 0, 0].")
    collection: str | None = Field(None, description="Existing collection to put it in. Default: the active one.")
    segments: int | None = Field(None, ge=3, le=256, description="Sides of uv_sphere, cylinder, cone (default 32).")
    rings: int | None = Field(None, ge=2, le=256, description="Rings of a uv_sphere (default 16).")


@mcp.tool(annotations=ADDITIVE)
def create_objects(objects: Annotated[list[ObjectSpec], Field(min_length=1, max_length=50)]) -> dict[str, Any]:
    """Create 1 to 50 mesh primitives (cube, uv_sphere, cylinder, cone, plane) with exact sizes in meters,
    position and rotation. The size is built into the mesh, so object scale stays 1. All or nothing: if any
    entry is invalid (for example a name that already exists), nothing is created. Returns each new object's
    real name and transform."""
    return _call("object.create", objects=[o.model_dump(exclude_none=True) for o in objects])


@mcp.tool(annotations=UPDATES)
def transform_object(
    name: str,
    location: Vec3 | None = None,
    rotation_deg: Vec3 | None = None,
    scale: float | Vec3 | None = None,
    mode: Literal["absolute", "relative"] = "absolute",
) -> dict[str, Any]:
    """Move, rotate or scale one object. absolute sets the values; relative changes them: location is added
    (move 20 cm right: location [0.2, 0, 0], mode relative), rotation degrees are added, scale multiplies.
    scale may be one number (uniform) or [x, y, z]. Give at least one of location, rotation_deg, scale.
    Values are in the object's parent space; for objects without a parent (the usual case) that is world space."""
    return _call("object.transform", name=name, location=location, rotation_deg=rotation_deg, scale=scale,
                 mode=mode)


@mcp.tool(annotations=UPDATES)
def apply_transform(
    name: str,
    location: bool = True,
    rotation: bool = True,
    scale: bool = True,
    wait_seconds: Annotated[int, Field(ge=0, le=600)] = 45,
) -> dict[str, Any]:
    """Bake an object's location, rotation and/or scale into its mesh (like Ctrl+A in Blender); the object
    looks the same afterwards. This rewrites mesh data, so it only runs after a person clicks Confirm in
    Blender (a popup, and the Studio Assistant sidebar panel). Tell the person to confirm in Blender. You cannot
    confirm it, and must never use another tool to do so. Refused while add-ons that run arbitrary Python for AI
    clients are enabled in that Blender. The tool waits up to wait_seconds (default 45, below
    common client time limits) and returns executed, cancelled or not_confirmed (then nothing changed; the
    request also expires in Blender a few seconds later, so it cannot be confirmed afterwards)."""
    first = _call("object.apply_transform", name=name, location=location, rotation=rotation, scale=scale,
                  expires_in=wait_seconds + REQUEST_GRACE_SECONDS)
    return _await_confirmation(first, wait_seconds)


def _await_confirmation(first, wait_seconds):
    """Wait for a person to answer a request in Blender; cancel it if nobody does in time."""
    if first.get("status") != "awaiting_confirmation":
        return first
    request_id = first["request_id"]
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        status = _call("request.status", request_id=request_id)
        if status["status"] != "awaiting_confirmation":
            return status
    _call("request.cancel", request_id=request_id)
    return {"request_id": request_id, "status": "not_confirmed", "summary": first["summary"],
            "message": f"Nobody confirmed in Blender within {wait_seconds} s; the request was cancelled and "
                       "nothing changed. Ask the person to watch Blender, then try again."}


@mcp.tool(annotations=READ_ONLY)
def get_object(name: str) -> dict[str, Any]:
    """Everything about one object: transform (rotation in degrees), exact dimensions, world bounding box,
    parent and children, collections, materials, visibility, selection, and mesh, camera or light details."""
    return _call("object.get", name=name)


@mcp.tool(annotations=SELECTION)
def select_objects(
    names: Annotated[list[str], Field(max_length=1000)],
    active: str | None = None,
    mode: Literal["replace", "add"] = "replace",
) -> dict[str, Any]:
    """Select objects by exact name. replace deselects everything else first (an empty list deselects all);
    add keeps the current selection. active (one of names) becomes the active object. If any name is
    unknown, nothing changes."""
    return _call("object.select", names=names, active=active, mode=mode)


@mcp.tool(annotations=UPDATES)
def rename_object(name: str, new_name: Annotated[str, Field(min_length=1)]) -> dict[str, Any]:
    """Rename one object. Fails if new_name is already used by another object (no automatic .001 names)."""
    return _call("object.rename", name=name, new_name=new_name)


@mcp.tool(annotations=ADDITIVE)
def duplicate_object(
    name: str,
    new_name: Annotated[str, Field(min_length=1)] | None = None,
    linked: bool = False,
    offset: Vec3 | None = None,
    collection: str | None = None,
) -> dict[str, Any]:
    """Copy one object. linked=false (default) makes an independent copy of its mesh/camera/light data;
    linked=true shares it, like Alt+D. offset [x, y, z] in meters moves the copy, e.g. [0.3, 0, 0] puts it
    30 cm to the right (in the parent's space if the object has a parent). The copy joins the source's
    collections, or `collection`. Children are not copied."""
    return _call("object.duplicate", name=name, new_name=new_name, linked=linked, offset=offset,
                 collection=collection)


@mcp.tool(annotations=UPDATES)
def delete_objects(
    names: Annotated[list[str], Field(min_length=1, max_length=100)],
    wait_seconds: Annotated[int, Field(ge=0, le=600)] = 45,
) -> dict[str, Any]:
    """Delete objects, all or none. Shows the person a preview in Blender and only deletes after they click
    Confirm there; you cannot confirm it and must never use another tool to do so. Tell the person to confirm
    in Blender. Refused while add-ons that run arbitrary Python for AI clients are enabled in that Blender.
    Waits up to wait_seconds and returns executed, cancelled or not_confirmed (then nothing changed).
    Ctrl+Z in Blender brings deleted objects back."""
    first = _call("object.delete", names=names, expires_in=wait_seconds + REQUEST_GRACE_SECONDS)
    return _await_confirmation(first, wait_seconds)


@mcp.tool(annotations=ADDITIVE)
def create_collection(name: Annotated[str, Field(min_length=1)], parent: str | None = None) -> dict[str, Any]:
    """Create an empty collection (default parent: the scene's top collection). The name must be unused."""
    return _call("collection.create", name=name, parent=parent)


@mcp.tool(annotations=UPDATES)
def rename_collection(name: str, new_name: Annotated[str, Field(min_length=1)]) -> dict[str, Any]:
    """Rename a collection of the current scene. The new name must be unused."""
    return _call("collection.rename", name=name, new_name=new_name)


@mcp.tool(annotations=UPDATES)
def move_to_collection(
    names: Annotated[list[str], Field(min_length=1, max_length=1000)],
    collection: str,
    mode: Literal["move", "link"] = "move",
) -> dict[str, Any]:
    """Put objects into a collection. move (default) also removes them from their other collections in this
    scene; link keeps them there too. If any name is unknown, nothing changes. To organize a scene, create
    the collections first with create_collection."""
    return _call("collection.move_objects", names=names, collection=collection, mode=mode)


HexColor = Annotated[str, Field(pattern=r"^#?[0-9A-Fa-f]{6}$")]
RGB = Annotated[list[Annotated[float, Field(ge=0, le=1)]], Field(min_length=3, max_length=3)]
Unit = Annotated[float, Field(ge=0, le=1)]


@mcp.tool(annotations=ADDITIVE)
def create_material(
    name: Annotated[str, Field(min_length=1)],
    base_color: HexColor | RGB | None = None,
    metallic: Unit | None = None,
    roughness: Unit | None = None,
    alpha: Unit | None = None,
) -> dict[str, Any]:
    """Create a new Principled BSDF material (not assigned to anything yet; use assign_material). The name
    must be unused. Values not given keep Blender's defaults (light grey, metallic 0, roughness 0.5, alpha 1).
    The viewport display color is set to match, so Solid view shows it too. base_color is "#RRGGBB" or
    [r, g, b] from 0 to 1, both sRGB as in color pickers and on the web (255 -> 1.0); results show it as hex and
    as the linear values Blender's own RGB fields display. metallic, roughness and alpha are 0 to 1
    (alpha 1 = opaque)."""
    return _call("material.create", name=name, base_color=base_color, metallic=metallic, roughness=roughness,
                 alpha=alpha)


@mcp.tool(annotations=UPDATES)
def update_material(
    name: str,
    base_color: HexColor | RGB | None = None,
    metallic: Unit | None = None,
    roughness: Unit | None = None,
    alpha: Unit | None = None,
    allow_shared: bool = False,
) -> dict[str, Any]:
    """Change base color, metallic, roughness and/or alpha of a material whose surface is a Principled BSDF
    (also sets its viewport display color). Refused, with nothing changed, when the material is used by more
    than one object or by other data, or is an asset; the error lists them. Only pass allow_shared=true after
    the person agreed to change all of them: it is your opt-in, not their approval. Refused when an input is
    driven by another node (e.g. a texture). Colors and values as in create_material (sRGB hex or [r, g, b]
    0 to 1; metallic, roughness, alpha 0 to 1)."""
    return _call("material.update", name=name, base_color=base_color, metallic=metallic, roughness=roughness,
                 alpha=alpha, allow_shared=allow_shared)


@mcp.tool(annotations=UPDATES)
def assign_material(
    material: str,
    objects: Annotated[list[str], Field(min_length=1, max_length=1000)],
    mode: Literal["add", "replace_slot", "replace_all"] = "add",
    slot: Annotated[int, Field(ge=0)] | None = None,
    allow_shared: bool = False,
) -> dict[str, Any]:
    """Give mesh, curve, text or metaball objects a material; all or nothing. add (default) keeps every
    existing material slot and appends one: an object without materials then shows it, but an object that
    already has materials LOOKS THE SAME (its faces keep their slots); check visible_change in the result.
    replace_slot puts it into slot `slot` (0 = first). replace_all leaves only this material, on every face;
    use the replace modes only when the person asked to replace. Materials left unused are listed in
    now_unused. Refused when an object shares its mesh with objects not in the list (they would change too);
    only pass allow_shared=true after the person agreed to that: it is your opt-in, not their approval."""
    return _call("material.assign", material=material, objects=objects, mode=mode, slot=slot,
                 allow_shared=allow_shared)


def main():
    mcp.run()


if __name__ == "__main__":
    main()
