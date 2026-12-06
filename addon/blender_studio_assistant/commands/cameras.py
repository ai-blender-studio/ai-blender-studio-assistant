# SPDX-License-Identifier: GPL-3.0-or-later
"""Cameras: create, set and frame. All inputs are checked before anything changes; one undo step per change.

Views (azimuth from the front toward the right side, elevation above the subject's center):
front 0/0 (camera at -Y), side 90/0 (camera at +X, Blender's Right view), top 0/90, three_quarter 45/25 and
hero 35/8 (a low three-quarter angle; a longer lens such as 85 mm gives the classic product look).
Framing uses Blender's own camera_fit_coords, so the render aspect ratio, sensor and camera type are honoured.
"""

import math

import bpy
from mathutils import Matrix, Vector

from .base import (CommandError, boolean, choice, degrees, get_collection, get_euler, get_object, look_rotation,
                   number, push_undo, require_local, require_not_overridden, require_unshared, set_euler, target_bounds,
                   text, vec3, view_direction)
from .objects import TAG
from .scene import _vec

TYPES = {"perspective": "PERSP", "orthographic": "ORTHO"}
TYPE_NAMES = {"PERSP": "perspective", "ORTHO": "orthographic", "PANO": "panoramic"}
VIEWS = {"front": (0, 0), "side": (90, 0), "top": (0, 90), "three_quarter": (45, 25), "hero": (35, 8)}
DATA_PATHS = {"type", "lens", "ortho_scale", "sensor_width", "clip_start", "clip_end"}


def get_camera(name, label="camera"):
    """A camera object by name, or the scene camera when name is None."""
    scene = bpy.context.scene
    if name is None:
        if scene.camera is None:
            raise CommandError("the scene has no camera; create one with create_camera, or name one")
        return scene.camera
    obj = get_object(name)
    if obj.type != "CAMERA":
        cameras = sorted(o.name for o in scene.objects if o.type == "CAMERA")
        raise CommandError(f"{label}: {obj.name!r} is a {obj.type.lower()} object, not a camera; cameras in this "
                           f"scene: {cameras}")
    return obj


def _require_no_camera_markers(scene, name):
    """Timeline markers bound to cameras switch scene.camera on every frame change, undoing a change here."""
    bound = sorted({m.camera.name for m in scene.timeline_markers if m.camera})
    if bound:
        raise CommandError(f"timeline markers switch the scene camera ({bound}), so making {name!r} the scene camera "
                           "would be undone at the next frame change. Nothing was changed. Bind a marker to it "
                           "instead (Timeline > Marker > Bind Camera to Markers)")


def camera_summary(obj):
    cam, scene = obj.data, bpy.context.scene
    out = {"name": obj.name, "type": TYPE_NAMES.get(cam.type, cam.type.lower()), "location": _vec(obj.location),
           "rotation_deg": degrees(get_euler(obj)), "world_location": _vec(obj.matrix_world.translation),
           "sensor_width_mm": round(cam.sensor_width, 6), "clip_start": round(cam.clip_start, 6),
           "clip_end": round(cam.clip_end, 6), "is_scene_camera": scene.camera == obj,
           "collections": [c.name for c in obj.users_collection], "created_by_assistant": bool(obj.get(TAG))}
    if cam.type == "PERSP":
        out["lens_mm"] = round(cam.lens, 6)
    elif cam.type == "ORTHO":
        out["ortho_scale"] = round(cam.ortho_scale, 6)
    return out


def _lens(value):
    return float(number(value, "lens_mm", minimum=1, maximum=5000))


def _ortho_scale(value):
    v = float(number(value, "ortho_scale", minimum=0, maximum=100000))
    if v <= 0:
        raise CommandError("ortho_scale must be above 0 (the width the camera sees, in meters)")
    return v


def _type_values(kind, lens_mm, ortho_scale):
    """Check lens_mm / ortho_scale against the camera type they would apply to."""
    out = {}
    if lens_mm is not None:
        if kind != "PERSP":
            raise CommandError("lens_mm applies to perspective cameras; use ortho_scale for orthographic ones")
        out["lens"] = _lens(lens_mm)
    if ortho_scale is not None:
        if kind != "ORTHO":
            raise CommandError("ortho_scale applies to orthographic cameras; use lens_mm for perspective ones")
        out["ortho_scale"] = _ortho_scale(ortho_scale)
    return out


# --- create ---

def create_camera(name, type="perspective", lens_mm=None, ortho_scale=None, location=None, rotation_deg=None,
                  collection=None, make_scene_camera=None):
    """A new camera with an unused name. Without rotation_deg it looks along +Y (the front view's direction).
    It becomes the scene camera only when the scene has none, unless make_scene_camera says otherwise."""
    scene = bpy.context.scene
    text(name, "name")
    if name in bpy.data.objects:
        raise CommandError(f"name: an object named {name!r} already exists; choose another name")
    kind = TYPES[choice(type, "type", tuple(TYPES))]
    values = _type_values(kind, lens_mm, ortho_scale)
    loc = vec3(location, "location") if location is not None else (0.0, 0.0, 0.0)
    rot = vec3(rotation_deg, "rotation_deg") if rotation_deg is not None else (90.0, 0.0, 0.0)
    if make_scene_camera is not None:
        boolean(make_scene_camera, "make_scene_camera")
    if make_scene_camera:
        _require_no_camera_markers(scene, name)
    auto = make_scene_camera is None and scene.camera is None and not any(m.camera for m in scene.timeline_markers)
    col = (get_collection(collection, scene) if collection is not None
           else bpy.context.view_layer.active_layer_collection.collection)
    require_local(col, "its contents")

    data = bpy.data.cameras.new(name)
    obj = bpy.data.objects.new(name, data)
    if obj.name != name:
        got = obj.name
        bpy.data.objects.remove(obj)
        bpy.data.cameras.remove(data)
        raise CommandError(f"Blender would name the camera {got!r} instead of {name!r}; use a shorter name")
    data.type = kind
    for key, value in values.items():
        setattr(data, key, value)
    obj.location = loc
    set_euler(obj, [math.radians(a) for a in rot])
    obj[TAG] = True
    data[TAG] = True
    col.objects.link(obj)
    previous = scene.camera
    if make_scene_camera or auto:
        scene.camera = obj
    bpy.context.view_layer.update()
    result = {"camera": camera_summary(obj), "undo_step": push_undo(f"AI Blender Studio: create camera {name}")}
    if scene.camera == obj and previous is not None:
        result["previous_scene_camera"] = previous.name
    return result


# --- set ---

def set_camera(name=None, type=None, lens_mm=None, ortho_scale=None, sensor_width_mm=None, clip_start=None,
               clip_end=None, make_scene_camera=False, allow_shared=False):
    """Change a camera's settings (default: the scene camera). make_scene_camera=true makes it the scene camera;
    false leaves the scene camera as it is."""
    boolean(make_scene_camera, "make_scene_camera")
    boolean(allow_shared, "allow_shared")
    obj = get_camera(name, "name")
    cam = obj.data
    kind = TYPES[choice(type, "type", tuple(TYPES))] if type is not None else cam.type
    values = _type_values(kind, lens_mm, ortho_scale)
    if type is not None:
        values["type"] = kind
    if sensor_width_mm is not None:
        values["sensor_width"] = float(number(sensor_width_mm, "sensor_width_mm", minimum=1, maximum=1000))
    for key, value in (("clip_start", clip_start), ("clip_end", clip_end)):
        if value is not None:
            values[key] = float(number(value, key, minimum=1e-6, maximum=1e9))
    start, end = values.get("clip_start", cam.clip_start), values.get("clip_end", cam.clip_end)
    if start >= end:
        raise CommandError(f"clip_start ({start:g}) must be below clip_end ({end:g})")
    if not values and not make_scene_camera:
        raise CommandError("give at least one setting to change")
    if make_scene_camera and bpy.context.scene.camera != obj:
        _require_no_camera_markers(bpy.context.scene, obj.name)
    require_local(obj)
    shared = []
    if values:
        require_local(cam, "its camera data")
        shared = require_unshared(obj, allow_shared, "camera")
        require_not_overridden(obj, "these settings", data_paths=set(values) & DATA_PATHS)
    for key, value in values.items():
        setattr(cam, key, value)
    scene = bpy.context.scene
    previous = scene.camera
    if make_scene_camera:
        scene.camera = obj
    result = {"camera": camera_summary(obj), "undo_step": push_undo(f"AI Blender Studio: set camera {obj.name}")}
    if make_scene_camera and previous != obj:
        result["previous_scene_camera"] = previous.name if previous else None
    if shared:
        result["changed_shared"] = shared
    return result


# --- frame ---

def frame_camera(objects, camera=None, view="front", margin=0.1, lens_mm=None, allow_shared=False):
    """Point the camera at the objects from a standard view and move it back until they fit the frame, leaving
    `margin` (a fraction of the frame on each side) free. Uses the camera's type, sensor and the render aspect
    ratio as they are now; lens_mm can be set in the same step. Orthographic cameras get a new ortho_scale."""
    azimuth, elevation = VIEWS[choice(view, "view", tuple(VIEWS))]
    margin = float(number(margin, "margin", minimum=0, maximum=0.45))
    boolean(allow_shared, "allow_shared")
    obj = get_camera(camera)
    cam = obj.data
    values = _type_values(cam.type, lens_mm, None) if lens_mm is not None else {}
    if cam.type == "PANO":
        raise CommandError(f"{obj.name!r} is a panoramic camera; set type perspective or orthographic first")
    corners, center, radius = target_bounds(objects)
    require_local(obj)
    shared = []
    if values or cam.type == "ORTHO":  # these write camera data
        require_local(cam, "its camera data")
        shared = require_unshared(obj, allow_shared, "camera")
    writes = set(values) | ({"ortho_scale"} if cam.type == "ORTHO" else set())
    require_not_overridden(obj, "the framing", transform=True, data_paths=writes)

    toward_camera = view_direction(azimuth, elevation)
    rotation = look_rotation(-toward_camera)
    scale = obj.matrix_world.to_scale()
    before = (obj.matrix_world.copy(), cam.lens, cam.ortho_scale)
    grow = 1 / (1 - 2 * margin)
    padded = [center + (c - center) * grow for c in corners]
    try:
        for key, value in values.items():
            setattr(cam, key, value)
        obj.matrix_world = Matrix.LocRotScale(obj.matrix_world.translation, rotation, scale)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        location, ortho = obj.camera_fit_coords(depsgraph, [x for c in padded for x in c])
        obj.matrix_world = Matrix.LocRotScale(location, rotation, scale)
        if cam.type == "ORTHO":
            cam.ortho_scale = ortho
        bpy.context.view_layer.update()
    except Exception:
        obj.matrix_world, cam.lens, cam.ortho_scale = before
        raise

    forward = rotation @ Vector((0, 0, -1))
    depths = [(c - location).dot(forward) for c in corners]
    warnings = []
    if min(depths) < cam.clip_start or max(depths) > cam.clip_end:
        warnings.append(f"part of the objects is outside the camera's clipping range ({cam.clip_start:g} to "
                        f"{cam.clip_end:g} m; they span {min(depths):.3g} to {max(depths):.3g} m from the camera): "
                        "use set_camera clip_start / clip_end")
    result = {"camera": camera_summary(obj), "view": view, "framed": [get_object(n).name for n in dict.fromkeys(objects)],
              "target_center": _vec(center), "distance_m": round((center - location).length, 6), "warnings": warnings,
              "undo_step": push_undo(f"AI Blender Studio: frame {obj.name} ({view})")}
    if shared:
        result["changed_shared"] = shared
    return result
