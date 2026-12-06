# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only scene inspection."""

from collections import Counter

import bpy

from .base import CommandError, degrees, get_euler, get_scene


def _vec(v):
    return [round(x, 6) for x in v]


def _collection_tree(col):
    return {
        "name": col.name,
        "objects": len(col.objects),
        "children": [_collection_tree(c) for c in col.children],
    }


def object_summary(obj):
    return {
        "name": obj.name,
        "type": obj.type,
        "data": obj.data.name if obj.data else None,
        "parent": obj.parent.name if obj.parent else None,
        "collections": [c.name for c in obj.users_collection],
        "location": _vec(obj.location),
        "rotation_euler": _vec(obj.rotation_euler),
        "rotation_deg": degrees(get_euler(obj)),
        "rotation_mode": obj.rotation_mode,
        "scale": _vec(obj.scale),
        "dimensions": _vec(obj.dimensions),
        "materials": [s.material.name if s.material else None for s in obj.material_slots],
        "hide_viewport": obj.hide_viewport,
        "hide_render": obj.hide_render,
    }


def inspect_scene(scene=None, include_objects=True, limit=200):
    """Overview of a scene: settings, collection tree, object counts and (up to `limit`) object summaries."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        raise CommandError("limit must be an integer >= 0")
    sc = get_scene(scene)
    objects = list(sc.objects)
    units = sc.unit_settings
    out = {
        "scene": sc.name,
        "file": bpy.data.filepath or None,
        "unsaved_changes": bpy.data.is_dirty,
        "frame": {"start": sc.frame_start, "end": sc.frame_end, "current": sc.frame_current, "fps": sc.render.fps},
        "units": {"system": units.system, "length_unit": units.length_unit, "scale_length": units.scale_length},
        "render_engine": sc.render.engine,
        "camera": sc.camera.name if sc.camera else None,
        "object_count": len(objects),
        "objects_by_type": dict(Counter(o.type for o in objects)),
        "collections": _collection_tree(sc.collection),
    }
    if include_objects:
        out["objects"] = [object_summary(o) for o in objects[:limit]]
        out["objects_truncated"] = len(objects) > limit
    return out
