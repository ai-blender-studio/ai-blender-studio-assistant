# SPDX-License-Identifier: GPL-3.0-or-later
"""Lights: create, update, and a three-point setup for product shots. All inputs are checked before anything
changes (settings that do not apply to the light's type are refused, not ignored); one undo step per change.

Units: power in watts (sun: W/m^2, as Blender shows it); color as sRGB "#RRGGBB" or [r, g, b] 0..1 like
materials; size = radius for point and spot lights, edge length for area lights (sun lights use angle_deg).
"""

import math

import bpy
from mathutils import Matrix

from .base import (CommandError, aim_point, boolean, choice, degrees, get_collection, get_euler, get_object,
                   linear_color, look_rotation, number, push_undo, require_local, require_not_overridden,
                   require_unshared, set_euler, srgb_hex, target_bounds, text, vec3, view_direction)
from .cameras import get_camera
from .objects import TAG
from .scene import _vec

TYPES = {"point": "POINT", "sun": "SUN", "spot": "SPOT", "area": "AREA"}
TYPE_NAMES = {v: k for k, v in TYPES.items()}
SHAPES = {"square": "SQUARE", "rectangle": "RECTANGLE", "disk": "DISK", "ellipse": "ELLIPSE"}
SHAPE_NAMES = {v: k for k, v in SHAPES.items()}
DEFAULT_POWER = {"POINT": 10.0, "SUN": 1.0, "SPOT": 10.0, "AREA": 10.0}  # what Blender's Add menu gives
DATA_PATHS = {"energy", "color", "shadow_soft_size", "size", "size_y", "shape", "spot_size", "spot_blend", "angle"}

# Three-point lighting: positions relative to the camera's direction around the subject (degrees), distance and
# light size in multiples of the subject's radius r, and target illuminance E. Power = E * pi * d^2, so exposure
# stays the same whatever the product's size (inverse-square law). Key:fill illuminance 4:1.
KEY_ILLUMINANCE = 4.0
THREE_POINT = (
    # name, azimuth (+ = toward the key side), elevation, distance, shape, size, size_y, illuminance
    ("Key Light", 55, 35, 4.0, "SQUARE", 2.0, None, KEY_ILLUMINANCE),
    ("Fill Light", -50, 15, 5.0, "SQUARE", 3.0, None, KEY_ILLUMINANCE / 4),
    ("Rim Light", -150, 40, 4.0, "RECTANGLE", 0.5, 3.0, KEY_ILLUMINANCE * 1.5),  # behind, opposite the key
)


def get_light(name, label="name"):
    obj = get_object(name)
    if obj.type != "LIGHT":
        lights = sorted(o.name for o in bpy.context.scene.objects if o.type == "LIGHT")
        raise CommandError(f"{label}: {obj.name!r} is a {obj.type.lower()} object, not a light; lights in this "
                           f"scene: {lights}")
    return obj


def light_summary(obj):
    d = obj.data
    color_hex, exact = srgb_hex(tuple(d.color))
    out = {"name": obj.name, "type": TYPE_NAMES.get(d.type, d.type.lower()), "power": round(d.energy, 6),
           "power_unit": "W/m^2" if d.type == "SUN" else "W", "color_hex": color_hex, "color_linear": _vec(d.color),
           "location": _vec(obj.location), "rotation_deg": degrees(get_euler(obj)),
           "world_location": _vec(obj.matrix_world.translation), "visible_to_camera": obj.visible_camera,
           "collections": [c.name for c in obj.users_collection], "created_by_assistant": bool(obj.get(TAG))}
    if not exact:
        out["color_hex_approximate"] = True
    if d.use_temperature:
        out["temperature_k"] = round(d.temperature, 3)  # Blender multiplies it with the color
    if d.type in ("POINT", "SPOT"):
        out["size"] = round(d.shadow_soft_size, 6)
    if d.type == "SPOT":
        out.update(spot_size_deg=round(math.degrees(d.spot_size), 6), spot_blend=round(d.spot_blend, 6))
    elif d.type == "AREA":
        out.update(shape=SHAPE_NAMES.get(d.shape, d.shape.lower()), size=round(d.size, 6))
        if d.shape in ("RECTANGLE", "ELLIPSE"):
            out["size_y"] = round(d.size_y, 6)
    elif d.type == "SUN":
        out["angle_deg"] = round(math.degrees(d.angle), 6)
    return out


def _settings(kind, current_shape, power=None, color=None, size=None, size_y=None, shape=None, spot_size_deg=None,
              spot_blend=None, angle_deg=None):
    """Validated light-data values to set, keyed by Blender property. Settings for other light types are refused."""
    name = TYPE_NAMES[kind]

    def only(allowed, param, which):
        if not allowed:
            raise CommandError(f"{param} applies to {which} lights, not to {name} lights")

    out = {}
    if power is not None:
        out["energy"] = float(number(power, "power", minimum=0, maximum=1e7))
    if color is not None:
        out["color"] = linear_color(color, "color")
    if size is not None:
        if kind == "SUN":
            raise CommandError("size does not apply to sun lights (they are infinitely far away); use angle_deg to "
                               "soften their shadows")
        out["size" if kind == "AREA" else "shadow_soft_size"] = float(number(size, "size", minimum=0, maximum=10000))
    if shape is not None:
        only(kind == "AREA", "shape", "area")
        out["shape"] = SHAPES[choice(shape, "shape", tuple(SHAPES))]
    if size_y is not None:
        only(kind == "AREA", "size_y", "area")
        if out.get("shape", current_shape) not in ("RECTANGLE", "ELLIPSE"):
            raise CommandError("size_y applies to rectangle and ellipse area lights; set shape too")
        out["size_y"] = float(number(size_y, "size_y", minimum=0, maximum=10000))
    if spot_size_deg is not None:
        only(kind == "SPOT", "spot_size_deg", "spot")
        out["spot_size"] = math.radians(number(spot_size_deg, "spot_size_deg", minimum=1, maximum=180))
    if spot_blend is not None:
        only(kind == "SPOT", "spot_blend", "spot")
        out["spot_blend"] = float(number(spot_blend, "spot_blend", minimum=0, maximum=1))
    if angle_deg is not None:
        only(kind == "SUN", "angle_deg", "sun")
        out["angle"] = math.radians(number(angle_deg, "angle_deg", minimum=0, maximum=180))
    return out


def _aim(rotation_deg, target, own_name):
    """('euler', radians) or ('target', point) or None; checked before anything changes."""
    if rotation_deg is not None and target is not None:
        raise CommandError("give rotation_deg or target, not both")
    if rotation_deg is not None:
        return "euler", [math.radians(a) for a in vec3(rotation_deg, "rotation_deg")]
    if target is not None:
        text(target, "target")
        if target == own_name:
            raise CommandError("a light cannot aim at itself")
        return "target", aim_point(target)
    return None


def _apply_aim(obj, aim):
    if aim is None:
        return
    kind, value = aim
    if kind == "euler":
        set_euler(obj, value)
        return
    bpy.context.view_layer.update()  # current world position, also for a light created a moment ago
    world = obj.matrix_world
    obj.matrix_world = Matrix.LocRotScale(world.translation, look_rotation(value - world.translation), world.to_scale())


def _new_light(name, kind, settings, collection):
    data = bpy.data.lights.new(name, kind)
    obj = bpy.data.objects.new(name, data)
    if obj.name != name:
        got = obj.name
        bpy.data.objects.remove(obj)
        bpy.data.lights.remove(data)
        raise CommandError(f"Blender would name the light {got!r} instead of {name!r}; use a shorter name")
    data.energy = DEFAULT_POWER[kind]
    for key, value in settings.items():
        setattr(data, key, value)
    obj[TAG] = True
    data[TAG] = True
    collection.objects.link(obj)
    return obj


def _remove_light(obj):
    data = obj.data
    bpy.data.objects.remove(obj)
    if data.users == 0:
        bpy.data.lights.remove(data)


def _collection(name):
    col = (get_collection(name, bpy.context.scene) if name is not None
           else bpy.context.view_layer.active_layer_collection.collection)
    require_local(col, "its contents")
    return col


def _new_name(name, label="name"):
    text(name, label)
    if name in bpy.data.objects:
        raise CommandError(f"{label}: an object named {name!r} already exists; choose another name")
    return name


# --- create / update ---

def create_light(name, type="point", power=None, color=None, location=None, rotation_deg=None, target=None,
                 size=None, size_y=None, shape=None, spot_size_deg=None, spot_blend=None, angle_deg=None,
                 collection=None):
    """A new light with an unused name. Aim it with rotation_deg, or with target (an object to point at)."""
    _new_name(name)
    kind = TYPES[choice(type, "type", tuple(TYPES))]
    settings = _settings(kind, "SQUARE", power, color, size, size_y, shape, spot_size_deg, spot_blend, angle_deg)
    loc = vec3(location, "location") if location is not None else (0.0, 0.0, 0.0)
    aim = _aim(rotation_deg, target, name)
    col = _collection(collection)
    obj = _new_light(name, kind, settings, col)
    try:
        obj.location = loc
        _apply_aim(obj, aim)
    except Exception:
        _remove_light(obj)
        raise
    bpy.context.view_layer.update()
    return {"light": light_summary(obj), "undo_step": push_undo(f"AI Blender Studio: create light {name}")}


def update_light(name, power=None, color=None, size=None, size_y=None, shape=None, spot_size_deg=None,
                 spot_blend=None, angle_deg=None, rotation_deg=None, target=None, allow_shared=False):
    """Change an existing light. Settings must fit its type (e.g. spot_size_deg only for spot lights)."""
    boolean(allow_shared, "allow_shared")
    obj = get_light(name)
    data = obj.data
    settings = _settings(data.type, getattr(data, "shape", None), power, color, size, size_y, shape, spot_size_deg,
                         spot_blend, angle_deg)
    aim = _aim(rotation_deg, target, obj.name)
    if not settings and aim is None:
        raise CommandError("give at least one setting to change")
    require_local(obj)
    shared = []
    if settings:
        require_local(data, "its light data")
        shared = require_unshared(obj, allow_shared, "light")
        require_not_overridden(obj, "these settings", data_paths=set(settings))
    if aim is not None:
        require_not_overridden(obj, "the new direction", transform=True)
    for key, value in settings.items():
        setattr(data, key, value)
    _apply_aim(obj, aim)
    bpy.context.view_layer.update()
    result = {"light": light_summary(obj), "undo_step": push_undo(f"AI Blender Studio: update light {obj.name}")}
    if shared:
        result["changed_shared"] = shared
    return result


# --- three-point lighting ---

def create_three_point_lighting(objects, camera=None, key_side="left", intensity=1.0, name_prefix="",
                                collection=None):
    """Key, fill and rim area lights around the objects, placed relative to the camera (default: the scene camera;
    without one, the front view). Sizes, distances and power scale with the objects, so it works for a ring or a
    sofa. The lights are hidden from the camera but still appear in reflections."""
    side = -1 if choice(key_side, "key_side", ("left", "right")) == "left" else 1  # camera-left = -azimuth
    scale = float(number(intensity, "intensity", minimum=0.01, maximum=100))
    if not isinstance(name_prefix, str) or any(ord(c) < 32 for c in name_prefix):
        raise CommandError("name_prefix must be text without control characters")
    names = [_new_name(f"{name_prefix}{spec[0]}", "name_prefix") for spec in THREE_POINT]
    _, center, radius = target_bounds(objects)
    cam = get_camera(camera) if camera is not None else bpy.context.scene.camera
    col = _collection(collection)

    warnings, azimuth0 = [], 0.0
    if cam is None:
        warnings.append("the scene has no camera: lights are placed for the front view (camera at -Y)")
    else:
        to_cam = cam.matrix_world.translation - center
        if math.hypot(to_cam.x, to_cam.y) > 1e-6:
            azimuth0 = math.degrees(math.atan2(to_cam.x, -to_cam.y))
        else:
            warnings.append(f"{cam.name!r} looks straight down: lights are placed for the front view")
    created = []
    try:
        for name, (_, azimuth, elevation, distance, shape, size, size_y, illuminance) in zip(names, THREE_POINT):
            d = distance * radius
            position = center + view_direction(azimuth0 + side * azimuth, elevation) * d
            settings = {"shape": shape, "size": size * radius, "energy": illuminance * math.pi * d * d * scale}
            if size_y is not None:
                settings["size_y"] = size_y * radius
            obj = _new_light(name, "AREA", settings, col)
            created.append(obj)
            obj.location = position
            obj.rotation_euler = look_rotation(center - position).to_euler()
            obj.visible_camera = False  # a softbox should light the product, not appear in the shot
    except Exception:
        for obj in created:
            _remove_light(obj)
        raise
    bpy.context.view_layer.update()
    others = sorted(o.name for o in bpy.context.scene.objects
                    if o.type == "LIGHT" and o not in created and not o.hide_render)
    if others:
        warnings.append(f"other lights still light the scene: {others}; hide them in renders for this setup alone")
    return {
        "lights": [light_summary(o) for o in created],
        "camera": cam.name if cam else None, "key_side": key_side, "target_center": _vec(center),
        "target_radius_m": round(radius, 6), "warnings": warnings,
        "undo_step": push_undo(f"AI Blender Studio: three-point lighting ({len(created)} lights)"),
    }
