# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared helpers for commands: errors, input validation, lookups, rotation, undo.

Validation is authoritative here: the socket is open to any local client that knows the shared password,
so nothing may rely on the MCP server having checked inputs already.
"""

import difflib
import math

import bpy
from mathutils import Euler, Quaternion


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
