# SPDX-License-Identifier: GPL-3.0-or-later
"""Object commands: create, transform, apply transform (confirmed in Blender), inspect, select.

Rules: data API and bmesh only (no bpy.ops except the undo push); validate everything before changing
anything; look objects up by name on every call; tag what we create; one undo step per change.
Units: meters and degrees. Blender is Z-up; in the front view +X is right and -Y points at the viewer.
"""

import math

import bmesh
import bpy
from mathutils import Matrix, Vector

from .. import pending
from .base import (CommandError, boolean, choice, degrees, get_collection, get_euler, get_object, number, push_undo,
                   require_local, scene_warnings, set_euler, text, vec3)
from .scene import _vec, object_summary

TAG = "bsa_created"  # custom property on everything this add-on creates
MAX_BATCH = 50
PRIMITIVES = ("cube", "uv_sphere", "cylinder", "cone", "plane")
DEFAULT_NAMES = {"cube": "Cube", "uv_sphere": "Sphere", "cylinder": "Cylinder", "cone": "Cone", "plane": "Plane"}
SPEC_FIELDS = {"type", "name", "dimensions", "location", "rotation_deg", "collection", "segments", "rings"}


# --- create ---

def _collection(name, scene, where):
    if name is None:
        return bpy.context.view_layer.active_layer_collection.collection
    col = get_collection(name, scene, f"{where}.collection")
    require_local(col, "its contents")
    return col


def _validate_spec(spec, where, scene, taken):
    if not isinstance(spec, dict):
        raise CommandError(f"{where} must be an object like {{\"type\": \"cube\"}}, got {spec!r}")
    unknown = set(spec) - SPEC_FIELDS
    if unknown:
        raise CommandError(f"{where}: unknown field(s) {sorted(unknown)}; allowed: {sorted(SPEC_FIELDS)}")
    kind = choice(spec.get("type"), f"{where}.type", PRIMITIVES)
    name = spec.get("name")
    if name is not None:
        text(name, f"{where}.name")
        if name in bpy.data.objects or name in taken:
            raise CommandError(f"{where}.name: an object named {name!r} already exists; choose another name")
    dims = vec3(spec.get("dimensions", (2, 2, 0) if kind == "plane" else (2, 2, 2)), f"{where}.dimensions")
    if kind == "plane":
        if dims[0] <= 0 or dims[1] <= 0 or dims[2] != 0:
            raise CommandError(f"{where}.dimensions: a plane needs [x, y, 0] with x and y above 0, got {list(dims)}")
    elif min(dims) <= 0:
        raise CommandError(f"{where}.dimensions: every size must be above 0 meters, got {list(dims)}")
    if "segments" in spec and kind in ("cube", "plane"):
        raise CommandError(f"{where}.segments only applies to uv_sphere, cylinder and cone")
    if "rings" in spec and kind != "uv_sphere":
        raise CommandError(f"{where}.rings only applies to uv_sphere")
    return {
        "type": kind,
        "name": name,
        "dimensions": dims,
        "location": vec3(spec.get("location", (0, 0, 0)), f"{where}.location"),
        "rotation": tuple(math.radians(a) for a in vec3(spec.get("rotation_deg", (0, 0, 0)), f"{where}.rotation_deg")),
        "collection": _collection(spec.get("collection"), scene, where),
        "segments": number(spec.get("segments", 32), f"{where}.segments", minimum=3, maximum=256, integer=True),
        "rings": number(spec.get("rings", 16), f"{where}.rings", minimum=2, maximum=256, integer=True),
    }


def _build(bm, spec):
    kind, segments = spec["type"], spec["segments"]
    if kind == "cube":
        bmesh.ops.create_cube(bm, size=1.0, calc_uvs=True)
    elif kind == "uv_sphere":
        bmesh.ops.create_uvsphere(bm, u_segments=segments, v_segments=spec["rings"], radius=0.5, calc_uvs=True)
    elif kind == "cylinder":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=segments, radius1=0.5, radius2=0.5, depth=1.0,
                              calc_uvs=True)
    elif kind == "cone":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=segments, radius1=0.5, radius2=0.0, depth=1.0,
                              calc_uvs=True)
    else:
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5, calc_uvs=True)


def _fit(bm, dims):
    """Center the geometry on the origin and scale each axis to the exact size (primitives are not exactly 1 m)."""
    lo = [min(v.co[i] for v in bm.verts) for i in range(3)]
    hi = [max(v.co[i] for v in bm.verts) for i in range(3)]
    for v in bm.verts:
        v.co = Vector([(v.co[i] - (lo[i] + hi[i]) / 2) * (dims[i] / (hi[i] - lo[i]) if hi[i] - lo[i] > 1e-12 else 1)
                       for i in range(3)])


def _remove(obj):
    mesh = obj.data
    bpy.data.objects.remove(obj)
    if mesh is not None and mesh.users == 0:
        bpy.data.meshes.remove(mesh)


def _create_one(spec):
    name = spec["name"] or DEFAULT_NAMES[spec["type"]]
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    try:
        bm.loops.layers.uv.new("UVMap")
        _build(bm, spec)
        _fit(bm, spec["dimensions"])
        bm.to_mesh(mesh)
    except Exception:
        bpy.data.meshes.remove(mesh)
        raise
    finally:
        bm.free()
    obj = bpy.data.objects.new(name, mesh)
    if spec["name"] and obj.name != spec["name"]:  # Blender shortened or changed it
        _remove(obj)
        raise CommandError(f"Blender would name the object {obj.name!r} instead of {spec['name']!r}; "
                           "use a shorter name")
    obj.location = spec["location"]
    obj.rotation_euler = spec["rotation"]
    obj[TAG] = True
    mesh[TAG] = True
    spec["collection"].objects.link(obj)
    return obj


def create_objects(objects):
    """Create 1..50 mesh primitives at exact sizes. All or nothing: any invalid entry creates none."""
    if not isinstance(objects, list) or not objects:
        raise CommandError("objects must be a non-empty list")
    if len(objects) > MAX_BATCH:
        raise CommandError(f"at most {MAX_BATCH} objects per call, got {len(objects)}")
    scene = bpy.context.scene
    specs, taken = [], set()
    for i, spec in enumerate(objects):
        specs.append(_validate_spec(spec, f"objects[{i}]", scene, taken))
        if specs[-1]["name"]:
            taken.add(specs[-1]["name"])
    created = []
    try:
        for spec in specs:
            created.append(_create_one(spec))
    except Exception:
        for obj in created:
            _remove(obj)
        raise
    bpy.context.view_layer.update()
    return {
        "created": [object_summary(o) for o in created],
        "undo_step": push_undo(f"AI Blender Studio: create {len(created)} object(s)"),
        "warnings": scene_warnings(scene),
    }


# --- transform ---

def transform_object(name, location=None, rotation_deg=None, scale=None, mode="absolute"):
    """Set (absolute) or change by (relative) location in meters, rotation in degrees and scale.
    Relative scale multiplies; a single number scales uniformly."""
    choice(mode, "mode", ("absolute", "relative"))
    if location is None and rotation_deg is None and scale is None:
        raise CommandError("give at least one of location, rotation_deg, scale")
    obj = get_object(name)
    require_local(obj)
    loc = vec3(location, "location") if location is not None else None
    rot = vec3(rotation_deg, "rotation_deg") if rotation_deg is not None else None
    if scale is None:
        sca = None
    elif isinstance(scale, (int, float)) and not isinstance(scale, bool):
        sca = (number(scale, "scale"),) * 3
    else:
        sca = vec3(scale, "scale")
    if sca is not None and any(abs(s) < 1e-9 for s in sca):
        raise CommandError("scale values must not be 0 (that would flatten the object)")

    relative = mode == "relative"
    if loc is not None:
        obj.location = (obj.location + Vector(loc)) if relative else loc
    if rot is not None:
        current = get_euler(obj)
        rad = [math.radians(a) for a in rot]
        set_euler(obj, [c + r for c, r in zip(current, rad)] if relative else rad)
    if sca is not None:
        obj.scale = [c * s for c, s in zip(obj.scale, sca)] if relative else sca
    bpy.context.view_layer.update()
    return {"object": object_summary(obj), "undo_step": push_undo(f"AI Blender Studio: transform {obj.name}"),
            "warnings": scene_warnings()}


# --- apply transform (rewrites mesh data, so a person confirms it in Blender) ---

def _check_applicable(obj):
    require_local(obj)
    if obj.type != "MESH":
        raise CommandError(f"{obj.name!r} is a {obj.type.lower()}; apply_transform works on mesh objects only")
    if obj.mode != "OBJECT":
        # In Edit Mode the real geometry is the edit mesh: Blender writes it back over the rewritten mesh when the
        # person leaves Edit Mode, so the object would change size and Ctrl+Z could not restore it.
        mode = obj.mode.replace("_", " ").title()
        tab = " (Tab)" if obj.mode == "EDIT" else ""
        raise CommandError(f"{obj.name!r} is in {mode} Mode; apply_transform only works in Object Mode. "
                           f"Leave {mode} Mode first{tab}")
    require_local(obj.data, "its mesh")
    if obj.data.users > 1:
        raise CommandError(f"the mesh of {obj.name!r} is shared by {obj.data.users} users; applying would change "
                           "the others too")
    if obj.children:
        raise CommandError(f"{obj.name!r} has children {[c.name for c in obj.children]}; not supported in v0.2")
    if any(s < 1e-9 for s in obj.scale):
        raise CommandError(f"{obj.name!r} has zero or negative (mirrored) scale; not supported in v0.2")


def _kept(basis, apply_location, apply_rotation, apply_scale):
    loc, rot, sca = basis.decompose()
    return Matrix.LocRotScale(None if apply_location else loc, None if apply_rotation else rot,
                              None if apply_scale else sca)


def _transform_dict(m):
    loc, rot, sca = m.decompose()
    return {"location": _vec(loc), "rotation_deg": degrees(rot.to_euler("XYZ")), "scale": _vec(sca)}


def _close(a, b, tol=1e-6):
    return all(abs(a[i][j] - b[i][j]) <= tol for i in range(4) for j in range(4))


def apply_transform(name, location=True, rotation=True, scale=True, expires_in=None):
    """Bake the chosen transform parts into the mesh so the object looks the same with those parts reset.
    Does not act: returns a request that a person confirms in Blender (pending.py). expires_in (seconds) ends
    the request when the caller stops waiting, so it cannot be confirmed later without the caller knowing."""
    flags = (boolean(location, "location"), boolean(rotation, "rotation"), boolean(scale, "scale"))
    if not any(flags):
        raise CommandError("choose at least one of location, rotation, scale to apply")
    if expires_in is not None:
        number(expires_in, "expires_in", minimum=1, maximum=3600)
    obj = get_object(name)
    _check_applicable(obj)
    basis = obj.matrix_basis.copy()
    kept = _kept(basis, *flags)
    parts = [p for p, on in zip(("location", "rotation", "scale"), flags) if on]
    if _close(basis, kept):
        return {"status": "no_change", "summary": f"{', '.join(parts)} of {obj.name!r} already applied"}
    obj_name = obj.name
    preview = {"object": obj_name, "apply": parts, "before": _transform_dict(basis), "after": _transform_dict(kept),
               "vertices": len(obj.data.vertices),
               "effect": "the object looks the same; its mesh vertices are rewritten and these transform parts reset"}
    after = preview["after"]
    lines = [f"Mesh: {preview['vertices']} vertices rewritten", f"Scale after: {after['scale']}",
             f"Rotation after: {after['rotation_deg']}", f"Location after: {after['location']}"]

    def action():
        o = get_object(obj_name)  # look up again: the scene may have changed while waiting
        _check_applicable(o)
        b = o.matrix_basis.copy()
        if not _close(b, basis):
            raise CommandError(f"{obj_name!r} was moved after the request was made; ask again")
        k = _kept(b, *flags)
        o.data.transform(k.inverted() @ b, shape_keys=True)
        o.matrix_basis = k
        o.data.update()
        bpy.context.view_layer.update()
        return {"object": object_summary(o), "undo_step": push_undo(f"AI Blender Studio: apply transform to {obj_name}")}

    req = pending.create(f"Apply {', '.join(parts)} of '{obj_name}'", lines, preview, action, expires_in)
    return {"status": pending.WAITING, "request_id": req.id, "summary": req.summary, "preview": preview,
            "how_to_confirm": pending.HOW_TO_CONFIRM}


# --- inspect ---

def get_object_info(name):
    """Everything about one object: transform, world bounds, hierarchy, visibility, mesh/camera/light data."""
    obj = get_object(name)
    view_layer = bpy.context.view_layer
    info = object_summary(obj)
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    info.update({
        "world_location": _vec(obj.matrix_world.translation),
        "world_bounds": {"min": _vec([min(c[i] for c in corners) for i in range(3)]),
                         "max": _vec([max(c[i] for c in corners) for i in range(3)])},
        "children": [c.name for c in obj.children],
        "visible": obj.visible_get(view_layer=view_layer),
        "selected": obj.select_get(view_layer=view_layer),
        "active": view_layer.objects.active == obj,
        "created_by_assistant": bool(obj.get(TAG)),
        "modifiers": [{"name": m.name, "type": m.type, "show_viewport": m.show_viewport} for m in obj.modifiers],
    })
    data = obj.data
    if obj.type == "MESH":
        info["mesh"] = {"vertices": len(data.vertices), "edges": len(data.edges), "faces": len(data.polygons),
                        "uv_layers": [layer.name for layer in data.uv_layers],
                        "shape_keys": len(data.shape_keys.key_blocks) if data.shape_keys else 0, "users": data.users}
    elif obj.type == "CAMERA":
        info["camera"] = {"type": data.type, "lens_mm": round(data.lens, 6), "sensor_width_mm": data.sensor_width,
                          "sensor_fit": data.sensor_fit, "clip_start": data.clip_start, "clip_end": data.clip_end,
                          "is_scene_camera": bpy.context.scene.camera == obj}
    elif obj.type == "LIGHT":
        light = {"type": data.type, "power_w": data.energy, "color": _vec(data.color),
                 "soft_size_m": data.shadow_soft_size}
        if data.type == "AREA":
            light.update(shape=data.shape, size_m=data.size)
        elif data.type == "SPOT":
            light.update(spot_size_deg=round(math.degrees(data.spot_size), 6), spot_blend=data.spot_blend)
        elif data.type == "SUN":
            light.update(angle_deg=round(math.degrees(data.angle), 6))
        info["light"] = light
    return info


# --- select ---

def select_objects(names, active=None, mode="replace"):
    """Select objects by name (replace the selection, or add to it) and optionally set the active object.
    All names are checked first: an unknown name selects nothing."""
    choice(mode, "mode", ("replace", "add"))
    if not isinstance(names, list):
        raise CommandError(f"names must be a list of object names, got {names!r}")
    view_layer = bpy.context.view_layer
    objs = [get_object(n) for n in names]
    hidden = [o.name for o in objs if o.name not in view_layer.objects]
    if hidden:
        raise CommandError(f"{hidden} are not in the current view layer (their collection is excluded)")
    if active is not None and active not in names:
        raise CommandError(f"active must be one of names, got {active!r}")
    if mode == "replace":
        for o in view_layer.objects:
            if o.select_get(view_layer=view_layer):
                o.select_set(False, view_layer=view_layer)
    for o in objs:
        o.select_set(True, view_layer=view_layer)
    if active is not None:
        view_layer.objects.active = get_object(active)
    return {
        "selected": sorted(o.name for o in view_layer.objects if o.select_get(view_layer=view_layer)),
        "active": view_layer.objects.active.name if view_layer.objects.active else None,
        "undo_step": push_undo("AI Blender Studio: select objects"),
    }
