# SPDX-License-Identifier: GPL-3.0-or-later
"""Object management: rename, duplicate, delete (delete is confirmed by a person in Blender).

Same rules as objects.py: validate everything first, look objects up by name every time, one undo step per
change, never a silent '.001' rename.
"""

import bpy
from mathutils import Vector

from .. import pending
from .base import (CommandError, boolean, get_collection, get_object, number, push_undo, require_local, text,
                   vec3)
from .objects import TAG
from .scene import object_summary

MAX_DELETE = 100


def _new_object_name(new_name, label="new_name"):
    text(new_name, label)
    if new_name in bpy.data.objects:
        raise CommandError(f"{label}: an object named {new_name!r} already exists; choose another name")
    return new_name


def rename_object(name, new_name):
    """Give an object a new, unused name."""
    obj = get_object(name)
    if new_name == obj.name:
        return {"object": object_summary(obj), "previous_name": obj.name, "undo_step": False, "note": "name unchanged"}
    _new_object_name(new_name)
    require_local(obj)
    old = obj.name
    obj.name = new_name
    if obj.name != new_name:  # Blender shortened or changed it
        obj.name = old
        raise CommandError(f"Blender would name it {obj.name!r} instead of {new_name!r}; use a shorter name")
    return {"object": object_summary(obj), "previous_name": old,
            "undo_step": push_undo(f"AI Blender Studio: rename {old} to {new_name}")}


def duplicate_object(name, new_name=None, linked=False, offset=None, collection=None):
    """Copy one object. linked=False copies its mesh/camera/light data too (independent copy); linked=True
    shares it (like Alt+D). The copy goes into the source's collections in this scene, or into `collection`.
    Children are not copied."""
    scene = bpy.context.scene
    obj = get_object(name)
    boolean(linked, "linked")
    shift = Vector(vec3(offset, "offset")) if offset is not None else Vector((0, 0, 0))
    if new_name is not None:
        _new_object_name(new_name)
    if collection is not None:
        targets = [get_collection(collection, scene)]
    else:
        in_scene = [scene.collection, *scene.collection.children_recursive]
        targets = [c for c in obj.users_collection if c in in_scene] or [scene.collection]
    for col in targets:
        require_local(col, "its contents")

    copy = obj.copy()
    if not linked and obj.data is not None:
        copy.data = obj.data.copy()
        copy.data[TAG] = True
    if new_name is not None:
        copy.name = new_name
        if copy.name != new_name:
            got = copy.name
            bpy.data.batch_remove([copy] + ([copy.data] if not linked and copy.data is not None else []))
            raise CommandError(f"Blender would name the copy {got!r}; use a shorter name")
    copy.location = obj.location + shift
    copy[TAG] = True
    for col in targets:
        col.objects.link(copy)
    bpy.context.view_layer.update()
    result = {"object": object_summary(copy), "source": obj.name, "linked_data": linked,
              "undo_step": push_undo(f"AI Blender Studio: duplicate {obj.name}")}
    if obj.children:
        result["note"] = f"children of {obj.name!r} were not copied: {[c.name for c in obj.children]}"
    return result


def _check_deletable(names, scene):
    objs = [get_object(n) for n in names]
    for obj in objs:
        require_local(obj)
        elsewhere = [s.name for s in obj.users_scene if s != scene]
        if elsewhere:
            raise CommandError(f"{obj.name!r} is also used in scene(s) {elsewhere}; deleting it would remove it there "
                               "too. Not supported in v0.2")
        orphans = [c.name for c in obj.children if c.name not in names]
        if orphans:
            raise CommandError(f"{obj.name!r} has children {orphans} that are not in the list; include them or "
                               "unparent them first")
    return objs


def delete_objects(names, expires_in=None):
    """Delete 1..100 objects of the current scene, all or none. Does not act: returns a request that a person
    confirms in Blender (pending.py). Their mesh/camera/light data stays in the file until it is saved, so
    Ctrl+Z restores everything."""
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise CommandError("names must be a non-empty list of object names")
    if len(names) > MAX_DELETE:
        raise CommandError(f"at most {MAX_DELETE} objects per request, got {len(names)}")
    if len(set(names)) != len(names):
        raise CommandError("names contains duplicates")
    if expires_in is not None:
        number(expires_in, "expires_in", minimum=1, maximum=3600)
    scene = bpy.context.scene
    objs = _check_deletable(names, scene)
    names = [o.name for o in objs]
    not_ours = [o.name for o in objs if not o.get(TAG)]
    preview = {
        "objects": [{"name": o.name, "type": o.type, "collections": [c.name for c in o.users_collection],
                     "created_by_assistant": bool(o.get(TAG))} for o in objs],
        "count": len(objs),
        "not_created_by_assistant": not_ours,
        "scene_camera": scene.camera.name if scene.camera in objs else None,
    }
    shown = ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
    lines = [f"Objects: {shown}"]
    if not_ours:
        lines.append(f"{len(not_ours)} of them were NOT created by AI Blender Studio")
    if preview["scene_camera"]:
        lines.append(f"'{preview['scene_camera']}' is the scene camera")
    lines.append("Ctrl+Z restores them")

    def action():
        to_delete = _check_deletable(names, bpy.context.scene)  # all must still exist and still be deletable
        for obj in to_delete:
            bpy.data.objects.remove(obj)
        bpy.context.view_layer.update()
        return {"deleted": names, "undo_step": push_undo(f"AI Blender Studio: delete {len(names)} object(s)")}

    req = pending.create(f"Delete {len(names)} object(s)", lines, preview, action, expires_in)
    return {"status": pending.WAITING, "request_id": req.id, "summary": req.summary, "preview": preview,
            "how_to_confirm": pending.HOW_TO_CONFIRM}
