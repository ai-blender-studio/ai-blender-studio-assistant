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
    confirm it, and must never use another tool to do so. Mesh objects in Object Mode only: refused for an object
    in Edit Mode, and while add-ons that run arbitrary Python for AI clients are enabled in that Blender. The
    tool waits up to wait_seconds (default 45, below common client time limits) and returns executed, cancelled or not_confirmed (then nothing changed; the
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


Positive = Annotated[float, Field(gt=0)]
Lens = Annotated[float, Field(ge=1, le=5000)]
Names = Annotated[list[str], Field(min_length=1, max_length=1000)]


@mcp.tool(annotations=ADDITIVE)
def create_camera(
    name: Annotated[str, Field(min_length=1)],
    type: Literal["perspective", "orthographic"] = "perspective",
    lens_mm: Lens | None = None,
    ortho_scale: Positive | None = None,
    location: Vec3 | None = None,
    rotation_deg: Vec3 | None = None,
    collection: str | None = None,
    make_scene_camera: bool | None = None,
) -> dict[str, Any]:
    """Create a camera (name must be unused). lens_mm is for perspective (Blender default 50; 85-100 suits
    products), ortho_scale (width seen, meters) for orthographic. Without rotation_deg it looks along +Y like the
    front view; usually call frame_camera next. It becomes the scene camera only if the scene has none, unless
    make_scene_camera is given."""
    return _call("camera.create", name=name, type=type, lens_mm=lens_mm, ortho_scale=ortho_scale, location=location,
                 rotation_deg=rotation_deg, collection=collection, make_scene_camera=make_scene_camera)


@mcp.tool(annotations=UPDATES)
def set_camera(
    name: str | None = None,
    type: Literal["perspective", "orthographic"] | None = None,
    lens_mm: Lens | None = None,
    ortho_scale: Positive | None = None,
    sensor_width_mm: Annotated[float, Field(ge=1, le=1000)] | None = None,
    clip_start: Positive | None = None,
    clip_end: Positive | None = None,
    make_scene_camera: bool = False,
    allow_shared: bool = False,
) -> dict[str, Any]:
    """Change a camera's settings (default: the scene camera). make_scene_camera=true makes it the camera that
    renders; false leaves that as it is. lens_mm needs a perspective camera, ortho_scale an orthographic one
    (change type in the same call). Refused when its camera data is shared with other cameras; only pass
    allow_shared=true after the person agreed. Re-run frame_camera after changing type or lens."""
    return _call("camera.set", name=name, type=type, lens_mm=lens_mm, ortho_scale=ortho_scale,
                 sensor_width_mm=sensor_width_mm, clip_start=clip_start, clip_end=clip_end,
                 make_scene_camera=make_scene_camera, allow_shared=allow_shared)


@mcp.tool(annotations=UPDATES)
def frame_camera(
    objects: Names,
    camera: str | None = None,
    view: Literal["front", "side", "top", "three_quarter", "hero"] = "front",
    margin: Annotated[float, Field(ge=0, le=0.45)] = 0.1,
    lens_mm: Lens | None = None,
    allow_shared: bool = False,
) -> dict[str, Any]:
    """Aim a camera (default: the scene camera) at objects from a standard view and move it so they fill the
    frame, leaving `margin` of the frame free on each side. Views: front (camera at -Y), side (from +X, Blender's
    Right view), top, three_quarter (45 deg to the right, 25 deg up), hero (35 deg right, 8 deg up: a low
    three-quarter product shot; pair it with lens_mm 85). Pass the product's objects, not the floor or backdrop.
    Uses the camera's current type and the render aspect ratio; set lens_mm here or type with set_camera first.
    Orthographic cameras get a new ortho_scale. Refused when constraints or animation control the camera."""
    return _call("camera.frame", objects=objects, camera=camera, view=view, margin=margin, lens_mm=lens_mm,
                 allow_shared=allow_shared)


@mcp.tool(annotations=ADDITIVE)
def create_light(
    name: Annotated[str, Field(min_length=1)],
    type: Literal["point", "sun", "spot", "area"] = "point",
    power: Annotated[float, Field(ge=0, le=1e7)] | None = None,
    color: HexColor | RGB | None = None,
    location: Vec3 | None = None,
    rotation_deg: Vec3 | None = None,
    target: str | None = None,
    size: Annotated[float, Field(ge=0)] | None = None,
    size_y: Annotated[float, Field(ge=0)] | None = None,
    shape: Literal["square", "rectangle", "disk", "ellipse"] | None = None,
    spot_size_deg: Annotated[float, Field(ge=1, le=180)] | None = None,
    spot_blend: Unit | None = None,
    angle_deg: Annotated[float, Field(ge=0, le=180)] | None = None,
    collection: str | None = None,
) -> dict[str, Any]:
    """Create a light (name must be unused). power: watts (sun: W/m^2; default as Blender's Add menu: 10 W, sun
    1). color: "#RRGGBB" or [r, g, b] 0 to 1 (sRGB). size: radius for point/spot, edge length for area (not for
    sun). Area: shape, and size_y for rectangle/ellipse. Spot: spot_size_deg (cone angle), spot_blend (edge
    softness 0-1). Sun: angle_deg (softens shadows). Aim with target (an object name) or rotation_deg, not both;
    lights shine along their -Z. Settings that do not fit the type are refused. Location default [0, 0, 0]."""
    return _call("light.create", name=name, type=type, power=power, color=color, location=location,
                 rotation_deg=rotation_deg, target=target, size=size, size_y=size_y, shape=shape,
                 spot_size_deg=spot_size_deg, spot_blend=spot_blend, angle_deg=angle_deg, collection=collection)


@mcp.tool(annotations=UPDATES)
def update_light(
    name: str,
    power: Annotated[float, Field(ge=0, le=1e7)] | None = None,
    color: HexColor | RGB | None = None,
    size: Annotated[float, Field(ge=0)] | None = None,
    size_y: Annotated[float, Field(ge=0)] | None = None,
    shape: Literal["square", "rectangle", "disk", "ellipse"] | None = None,
    spot_size_deg: Annotated[float, Field(ge=1, le=180)] | None = None,
    spot_blend: Unit | None = None,
    angle_deg: Annotated[float, Field(ge=0, le=180)] | None = None,
    rotation_deg: Vec3 | None = None,
    target: str | None = None,
    allow_shared: bool = False,
) -> dict[str, Any]:
    """Change an existing light: power, color, size, type-specific settings (as in create_light) and direction
    (target or rotation_deg). All or nothing; settings that do not fit its type are refused. Move it with
    transform_object. Refused when its light data is shared with other lights (only pass allow_shared=true after
    the person agreed) or when animation or constraints would undo the change."""
    return _call("light.update", name=name, power=power, color=color, size=size, size_y=size_y, shape=shape,
                 spot_size_deg=spot_size_deg, spot_blend=spot_blend, angle_deg=angle_deg, rotation_deg=rotation_deg,
                 target=target, allow_shared=allow_shared)


@mcp.tool(annotations=ADDITIVE)
def create_three_point_lighting(
    objects: Names,
    camera: str | None = None,
    key_side: Literal["left", "right"] = "left",
    intensity: Annotated[float, Field(ge=0.01, le=100)] = 1.0,
    name_prefix: str = "",
    collection: str | None = None,
) -> dict[str, Any]:
    """Light a product with three soft area lights, placed relative to the camera (default: the scene camera;
    without one, the front view): Key (square softbox, 55 deg to the camera's key_side, 35 deg up), Fill (larger,
    50 deg to the other side, 15 deg up, a quarter of the key's light) and Rim (tall strip behind, opposite the
    key, 40 deg up) for edge highlights. Distance, size and power scale with the objects, so exposure is the same
    for a ring or a sofa; intensity multiplies all three. Pass the product, not the floor. The lights are hidden
    from the camera but show in reflections. Names: name_prefix + "Key Light" etc. (must be unused). Existing
    lights stay on; the result warns about them."""
    return _call("light.three_point", objects=objects, camera=camera, key_side=key_side, intensity=intensity,
                 name_prefix=name_prefix, collection=collection)


def main():
    mcp.run()


if __name__ == "__main__":
    main()
