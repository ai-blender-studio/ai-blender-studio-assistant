# SPDX-License-Identifier: GPL-3.0-or-later
"""Collections: create, rename, and move or link objects into them. All-or-nothing, one undo step each."""

import bpy

from .base import CommandError, choice, get_collection, get_object, push_undo, require_local, text
from .objects import TAG

MAX_OBJECTS = 1000


def _summary(col):
    return {"name": col.name, "objects": sorted(o.name for o in col.objects),
            "children": [c.name for c in col.children], "created_by_assistant": bool(col.get(TAG))}


def _new_collection_name(new_name, scene, label):
    text(new_name, label)
    if new_name in bpy.data.collections or new_name == scene.collection.name:
        raise CommandError(f"{label}: a collection named {new_name!r} already exists; choose another name")
    return new_name


def create_collection(name, parent=None):
    """Create an empty collection inside `parent` (default: the scene's top collection)."""
    scene = bpy.context.scene
    _new_collection_name(name, scene, "name")
    parent_col = get_collection(parent, scene, "parent") if parent is not None else scene.collection
    require_local(parent_col, "its contents")
    col = bpy.data.collections.new(name)
    if col.name != name:
        got = col.name
        bpy.data.collections.remove(col)
        raise CommandError(f"Blender would name it {got!r} instead of {name!r}; use a shorter name")
    col[TAG] = True
    parent_col.children.link(col)
    return {"collection": _summary(col), "parent": parent_col.name,
            "undo_step": push_undo(f"AI Blender Studio: create collection {name}")}


def rename_collection(name, new_name):
    scene = bpy.context.scene
    col = get_collection(name, scene, "name")
    if col == scene.collection:
        raise CommandError("the scene's top collection cannot be renamed")
    if new_name == col.name:
        return {"collection": _summary(col), "previous_name": col.name, "undo_step": False, "note": "name unchanged"}
    _new_collection_name(new_name, scene, "new_name")
    require_local(col)
    old = col.name
    col.name = new_name
    if col.name != new_name:
        got = col.name
        col.name = old
        raise CommandError(f"Blender would name it {got!r} instead of {new_name!r}; use a shorter name")
    return {"collection": _summary(col), "previous_name": old,
            "undo_step": push_undo(f"AI Blender Studio: rename collection {old} to {new_name}")}


def _other_scenes_using(col, scene):
    return [s.name for s in bpy.data.scenes
            if s != scene and (col == s.collection or col in s.collection.children_recursive)]


def move_to_collection(names, collection, mode="move"):
    """Put objects into a collection. move: also take them out of every other collection of this scene;
    taking them out of a collection that another scene also uses is refused (it would change that scene).
    link: keep them where they are too. A target collection shared with other scenes shows the objects there
    as well, as in Blender. All names are checked first: one unknown name changes nothing."""
    choice(mode, "mode", ("move", "link"))
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise CommandError("names must be a non-empty list of object names")
    if len(names) > MAX_OBJECTS:
        raise CommandError(f"at most {MAX_OBJECTS} objects per call, got {len(names)}")
    scene = bpy.context.scene
    target = get_collection(collection, scene, "collection")
    require_local(target, "its contents")
    objs = [get_object(n) for n in dict.fromkeys(names)]
    in_scene = [scene.collection, *scene.collection.children_recursive]
    for obj in objs:
        require_local(obj)
        if mode == "move":
            for col in obj.users_collection:
                if col in in_scene and col != target:
                    require_local(col, "its contents")
                    shared = _other_scenes_using(col, scene)
                    if shared:
                        raise CommandError(
                            f"{obj.name!r} is in collection {col.name!r}, which scene(s) {shared} also use; moving "
                            "it out would change them too. Use mode 'link', or move it in those scenes yourself")
    for obj in objs:
        if obj.name not in target.objects:
            target.objects.link(obj)
        if mode == "move":
            for col in list(obj.users_collection):
                if col in in_scene and col != target:
                    col.objects.unlink(obj)
    return {
        "collection": target.name,
        "objects": [{"name": o.name, "collections": [c.name for c in o.users_collection]} for o in objs],
        "undo_step": push_undo(f"AI Blender Studio: {mode} {len(objs)} object(s) to {target.name}"),
    }
