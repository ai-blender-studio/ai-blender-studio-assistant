# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared helpers for commands: errors, input validation, lookups, rotation, undo.

Validation is authoritative here: the socket is open to any local client that knows the shared password,
so nothing may rely on the MCP server having checked inputs already.
"""

import difflib
import math
import re

import bpy
from bpy_extras.anim_utils import action_get_channelbag_for_slot
from mathutils import Color, Euler, Quaternion, Vector


class CommandError(Exception):
    """A problem the caller can fix (bad name, bad value). Reported without a traceback."""


# --- validation ---

def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def number(value, name, *, minimum=None, maximum=None, integer=False):
    if integer and not (isinstance(value, int) and not isinstance(value, bool)):
        raise CommandError(f"{name} must be a whole number, got {value!r}")
    if not _is_number(value):
        raise CommandError(f"{name} must be a finite number, got {value!r}")
    if minimum is not None and value < minimum:
        raise CommandError(f"{name} must be at least {minimum}, got {value}")
    if maximum is not None and value > maximum:
        raise CommandError(f"{name} must be at most {maximum}, got {value}")
    return value


def vec3(value, name):
    if not isinstance(value, (list, tuple)) or len(value) != 3 or not all(_is_number(v) for v in value):
        raise CommandError(f"{name} must be a list of 3 finite numbers [x, y, z], got {value!r}")
    return tuple(float(v) for v in value)


def choice(value, name, options):
    if value not in options:
        raise CommandError(f"{name} must be one of {list(options)}, got {value!r}")
    return value


def text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise CommandError(f"{name} must be a non-empty string, got {value!r}")
    if any(ord(c) < 32 for c in value):
        raise CommandError(f"{name} must not contain control characters")
    return value


def boolean(value, name):
    if not isinstance(value, bool):
        raise CommandError(f"{name} must be true or false, got {value!r}")
    return value


HEX = re.compile(r"#?[0-9A-Fa-f]{6}")


def linear_color(value, name):
    """sRGB "#RRGGBB" or [r, g, b] in 0..1 (as in color pickers and on the web) -> scene-linear (r, g, b),
    converted with Blender's color management."""
    help_text = f"{name} must be '#RRGGBB' or [r, g, b] with values from 0 to 1 (sRGB, e.g. 255 -> 1.0)"
    if isinstance(value, str):
        if not HEX.fullmatch(value):
            raise CommandError(f"{help_text}, got {value!r}")
        digits = value.lstrip("#")
        srgb = [int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    elif isinstance(value, (list, tuple)) and len(value) == 3:
        srgb = [float(number(v, f"{name}[{i}]", minimum=0, maximum=1)) for i, v in enumerate(value)]
    else:
        raise CommandError(f"{help_text}, got {value!r}")
    return tuple(Color(srgb).from_srgb_to_scene_linear())


def srgb_hex(linear):
    """(hex, exact): exact is False when the color is outside sRGB and the hex is clamped."""
    srgb = Color(linear).from_scene_linear_to_srgb()
    exact = all(-1e-6 <= c <= 1 + 1e-6 for c in srgb)
    return "#" + "".join(f"{round(min(max(c, 0.0), 1.0) * 255):02X}" for c in srgb), exact


# --- lookups ---

def get_scene(name=None):
    """The named scene, or the current one when name is None."""
    if name is None:
        return bpy.context.scene
    scene = bpy.data.scenes.get(name)
    if scene is None:
        raise CommandError(f"no scene named {name!r}; scenes: {[s.name for s in bpy.data.scenes]}")
    return scene


def get_object(name, scene=None):
    """An object of the current scene, looked up by name on every call (undo replaces Blender's data, so
    references must never be kept between commands)."""
    text(name, "name")
    scene = scene or bpy.context.scene
    obj = scene.objects.get(name)
    if obj is None:
        close = difflib.get_close_matches(name, [o.name for o in scene.objects], n=3)
        hint = f"; did you mean {close}?" if close else ""
        raise CommandError(f"no object named {name!r} in scene {scene.name!r}{hint}")
    return obj


def get_collection(name, scene=None, label="collection"):
    """A collection in the scene's hierarchy, or the scene's own top collection by its name."""
    scene = scene or bpy.context.scene
    text(name, label)
    if name == scene.collection.name:
        return scene.collection
    col = bpy.data.collections.get(name)
    if col is None or col not in scene.collection.children_recursive:
        names = [c.name for c in scene.collection.children_recursive]
        raise CommandError(f"{label}: no collection {name!r} in scene {scene.name!r}; collections: {names}")
    return col


def require_local(datablock, what="it"):
    """Refuse to change data linked from another .blend file (it would be lost or is read-only)."""
    if getattr(datablock, "library", None) is not None:
        raise CommandError(f"{datablock.name!r} is linked from another file ({datablock.library.filepath}); "
                           f"{what} cannot be changed here")


def shared_with(obj):
    """Other objects (in use) that share obj's data: changing the data changes them too."""
    return sorted(o.name for o in bpy.data.objects if o.data == obj.data and o != obj and o.users > 0)


def require_unshared(obj, allow_shared, what):
    others = shared_with(obj)
    if others and not allow_shared:
        raise CommandError(f"the {what} data of {obj.name!r} is shared with {others}; changing it changes them too. "
                           "Nothing was changed. Ask the person first; then pass allow_shared=true")
    return others


# --- things that would silently undo a change ---

TRANSFORM_PATHS = {"location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "delta_location",
                   "delta_rotation_euler", "delta_rotation_quaternion", "matrix_world"}


def animated_paths(id_data):
    """Data paths driven by keyframes (Blender 5 slotted actions) or drivers; '(NLA)' when NLA strips exist."""
    anim = id_data.animation_data
    if anim is None:
        return set()
    paths = {d.data_path for d in anim.drivers}
    if anim.action is not None:
        bag = action_get_channelbag_for_slot(anim.action, anim.action_slot)
        if bag is not None:
            paths |= {fc.data_path for fc in bag.fcurves}
    if any(track.strips for track in anim.nla_tracks):
        paths.add("(NLA)")
    return paths


def require_not_overridden(obj, what, transform=False, data_paths=()):
    """Refuse when constraints, keyframes or drivers would replace the change at the next scene update."""
    reasons = []
    holder = obj
    while transform and holder is not None:  # the object, then every parent above it (a turntable, a rig)
        who = "" if holder is obj else f"parent {holder.name!r} with "
        constraints = [c.name for c in holder.constraints if c.enabled]
        if constraints:
            reasons.append(f"{who}constraints {constraints}")
        moving = sorted(p for p in animated_paths(holder) if p in TRANSFORM_PATHS or p == "(NLA)")
        if moving:
            reasons.append(f"{who}animation on {moving}")
        holder = holder.parent
    if data_paths and obj.data is not None:
        driven = sorted(p for p in animated_paths(obj.data) if p in data_paths or p == "(NLA)")
        if driven:
            reasons.append(f"animation on its data {driven}")
    if reasons:
        raise CommandError(f"{obj.name!r} has {' and '.join(reasons)}, which would replace {what} as soon as the scene "
                           "updates. Nothing was changed. Remove or disable them first")


# --- geometry: what to frame or light, and aiming ---

GEOMETRY_TYPES = ("MESH", "CURVE", "SURFACE", "FONT", "META", "CURVES", "POINTCLOUD", "VOLUME", "GREASEPENCIL")


def target_bounds(names, label="objects"):
    """World-space bounding box of the objects' evaluated geometry (modifiers included):
    (8 box corners, center, radius of the enclosing sphere). Refuses non-geometry and zero-size targets."""
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise CommandError(f"{label} must be a non-empty list of object names")
    if len(names) > 1000:
        raise CommandError(f"at most 1000 {label} per call, got {len(names)}")
    objs = [get_object(n) for n in dict.fromkeys(names)]
    depsgraph = bpy.context.evaluated_depsgraph_get()
    points = []
    for obj in objs:
        if obj.type not in GEOMETRY_TYPES:
            raise CommandError(f"{label}: {obj.name!r} is a {obj.type.lower()} object, not geometry; pass the objects "
                               "to show or light (the product), not cameras, lights or empties")
        evaluated = obj.evaluated_get(depsgraph)
        points += [evaluated.matrix_world @ Vector(c) for c in evaluated.bound_box]
    lo = Vector([min(p[i] for p in points) for i in range(3)])
    hi = Vector([max(p[i] for p in points) for i in range(3)])
    radius = (hi - lo).length / 2
    if radius < 1e-6:
        raise CommandError(f"{label} {[o.name for o in objs]} have no size (empty geometry); nothing to frame or light")
    corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    return corners, (lo + hi) / 2, radius


def aim_point(name, label="target"):
    """Where to aim at an object: the center of its geometry, or its origin for cameras, lights and empties."""
    obj = get_object(name)
    if obj.type in GEOMETRY_TYPES:
        return target_bounds([obj.name], label)[1]
    return obj.matrix_world.translation.copy()


def view_direction(azimuth_deg, elevation_deg):
    """Unit vector from the subject toward the viewer. Azimuth 0 = front (-Y), 90 = right side (+X)."""
    az, el = math.radians(azimuth_deg), math.radians(elevation_deg)
    return Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))


def look_rotation(direction):
    """Rotation that points a camera's or light's -Z along `direction`, with +Y up (straight down: no roll)."""
    if direction.length < 1e-9:
        raise CommandError("cannot aim at a point at the same place as the object itself")
    return direction.to_track_quat("-Z", "Y")


# --- rotation in degrees, whatever the object's rotation mode ---

def get_euler(obj):
    """Rotation as an Euler in radians: the object's own order, or XYZ for quaternion / axis-angle objects."""
    if obj.rotation_mode == "QUATERNION":
        return obj.rotation_quaternion.to_euler("XYZ")
    if obj.rotation_mode == "AXIS_ANGLE":
        angle, *axis = obj.rotation_axis_angle
        return Quaternion(axis, angle).to_euler("XYZ")
    return obj.rotation_euler.copy()


def set_euler(obj, radians):
    if obj.rotation_mode == "QUATERNION":
        obj.rotation_quaternion = Euler(radians, "XYZ").to_quaternion()
    elif obj.rotation_mode == "AXIS_ANGLE":
        axis, angle = Euler(radians, "XYZ").to_quaternion().to_axis_angle()
        obj.rotation_axis_angle = (angle, *axis)
    else:
        obj.rotation_euler = Euler(radians, obj.rotation_mode)


def degrees(euler):
    return [round(math.degrees(a), 6) for a in euler]


# --- results ---

def push_undo(message):
    """One undo step for the change just made. True when Blender accepted it."""
    try:
        return "FINISHED" in bpy.ops.ed.undo_push(message=message)
    except RuntimeError:
        return False


def scene_warnings(scene=None):
    scene = scene or bpy.context.scene
    scale = scene.unit_settings.scale_length
    if abs(scale - 1.0) > 1e-9:
        return [f"scene unit scale is {scale:g}, not 1: sizes here are Blender units; "
                f"one unit shows as {scale:g} m in Blender's interface"]
    return []
