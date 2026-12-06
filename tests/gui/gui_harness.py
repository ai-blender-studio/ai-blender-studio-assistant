# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside a real Blender window, started by tests/run_gui_tests.py (never by hand on a real project).

Proves the path every command takes in a user's Blender: the Start Server operator, the socket thread (with the
shared password), and the bpy.app.timers pump on the main thread. Then, for every scene-changing command, that
it works from the timer AND that one Ctrl+Z (ed.undo) takes it back: create, transform, select, apply_transform,
rename, duplicate, delete, create/rename collection, move to collection, create/update/assign material (replace_all:
slots and face assignment both come back), create/set/frame camera (the scene camera, the transform and the ortho
scale come back), create/update light and three-point lighting. Then a whole perfume-bottle workflow (18 calls, one
of them refused) is undone one Ctrl+Z at a time, each landing exactly on the scene before that call, and redone.
Last, an object a person is editing in Edit Mode: apply_transform is refused and changes nothing; delete_objects is
confirmed, and Ctrl+Z brings the object back in Edit Mode with the unsaved edit. Destructive requests are confirmed
by calling the Confirm operator (what the button calls); no button is clicked.

The probe and Edit Mode commands below are registered by this test only; they are not part of the add-on.
"""

import importlib
import json
import os
import queue
import socket
import sys
import threading
import traceback

import addon_utils
import bmesh
import bpy

MODULE = "bl_ext.user_default.blender_studio_assistant"
RESULT_FILE = os.environ["BSA_GUI_RESULT"]
PROBE_NAME = "BSA_GUI_Probe"
UNDO_MESSAGE = "AI Blender Studio: GUI probe"
WATCHDOG_SECONDS = 120

results = {"checks": {}, "info": {}}
state = {"script_done": False, "port": None, "server": None, "token": None}
replies, client_errors = {}, []
client_done = threading.Event()
main_jobs = queue.Queue()  # checks the client thread asks the main thread to run between commands


def check(name, ok, detail=""):
    results["checks"][name] = {"ok": bool(ok), "detail": "" if detail in (None, "") else str(detail)}


def finish():
    """Write the result and exit hard, so no quit dialog or leftover timer can keep Blender open."""
    try:
        with open(RESULT_FILE, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
    finally:
        sys.stdout.flush()
        ok = bool(results["checks"]) and all(c["ok"] for c in results["checks"].values())
        os._exit(0 if ok else 1)


def window_override():
    return bpy.context.temp_override(window=bpy.context.window_manager.windows[0])


def undo():
    with window_override():
        return sorted(bpy.ops.ed.undo())


def round3(v):
    return [round(x, 4) for x in v]


def world_verts(name):
    obj = bpy.data.objects[name]
    return [tuple(round(c, 4) for c in obj.matrix_world @ v.co) for v in obj.data.vertices]


def selection():
    vl = bpy.context.view_layer
    return sorted(o.name for o in vl.objects if o.select_get()), (vl.objects.active.name if vl.objects.active else None)


# --- test-only probe command, runs inside the timer pump ---

def push_undo():
    attempts = {}
    try:
        attempts["plain"] = sorted(bpy.ops.ed.undo_push(message=UNDO_MESSAGE))
    except Exception as exc:
        attempts["plain"] = f"{type(exc).__name__}: {exc}"
    return attempts


def gui_probe():
    ctx = bpy.context
    found = {
        "ran_after_startup_script": state["script_done"],
        "main_thread": threading.current_thread() is threading.main_thread(),
        "window": ctx.window is not None,
        "scene": ctx.scene.name if ctx.scene else None,
        "view_layer": ctx.view_layer.name if ctx.view_layer else None,
    }
    mesh = bpy.data.meshes.new(PROBE_NAME)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2.0)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(PROBE_NAME, mesh)
    ctx.scene.collection.objects.link(obj)
    obj.select_set(True, view_layer=ctx.view_layer)
    ctx.view_layer.objects.active = obj
    found["created"] = obj.name
    found["selected"] = obj.select_get(view_layer=ctx.view_layer)
    found["active"] = ctx.view_layer.objects.active == obj
    found["undo_push"] = push_undo()
    return found


# --- main-thread checks, one per step (run between the client's commands) ---

def after_probe(reply):
    p = reply.get("result") or {}
    results["info"]["probe"] = p
    check("probe_command_ok", reply.get("ok"), reply.get("error"))
    check("ran_from_event_loop_timer", p.get("ran_after_startup_script") is True)
    check("ran_on_main_thread", p.get("main_thread") is True)
    check("context_scene_available", p.get("scene"), p.get("scene"))
    check("context_view_layer_available", p.get("view_layer"), p.get("view_layer"))
    check("data_api_create", p.get("created") == PROBE_NAME, p.get("created"))
    check("select_and_activate", p.get("selected") and p.get("active"))
    check("undo_push_accepted", "FINISHED" in json.dumps(p.get("undo_push")), p.get("undo_push"))
    result = undo() if PROBE_NAME in bpy.data.objects else "probe object missing"
    check("undo_removes_probe_object", PROBE_NAME not in bpy.data.objects, result)


def after_create(reply):
    ok = reply.get("ok") and reply["result"]["undo_step"] and "U1" in bpy.data.objects
    dims = round3(bpy.data.objects["U1"].dimensions) if "U1" in bpy.data.objects else None
    check("create_objects_from_timer", ok and dims == [1.0, 2.0, 0.5], reply.get("error") or dims)
    result = undo()
    check("undo_create", "U1" not in bpy.data.objects, result)


def after_create_again(reply):
    check("create_again_after_undo", reply.get("ok") and "U1" in bpy.data.objects, reply.get("error"))


def after_create_two(reply):
    both = "M1" in bpy.data.objects and "M2" in bpy.data.objects
    check("create_two_objects", reply.get("ok") and both, reply.get("error"))
    result = undo()
    check("one_undo_removes_both", "M1" not in bpy.data.objects and "M2" not in bpy.data.objects
          and "U1" in bpy.data.objects, result)


def after_transform(reply):
    obj = bpy.data.objects["U1"]
    check("transform_from_timer", reply.get("ok") and round3(obj.location) == [0.2, 0.0, 0.0]
          and round3(obj.rotation_euler) == [0.0, 0.0, 0.7854], reply.get("error") or round3(obj.location))
    result = undo()
    obj = bpy.data.objects["U1"]  # undo replaced the data: look it up again
    check("undo_transform", round3(obj.location) == [0.0, 0.0, 0.0] and round3(obj.rotation_euler) == [0.0, 0.0, 0.0],
          f"{result} location={round3(obj.location)}")
    state["selection_before"] = selection()


def after_select(reply):
    check("select_from_timer", reply.get("ok") and selection() == (["U1"], "U1"), reply.get("error") or selection())
    result = undo()
    check("undo_select", selection() == state["selection_before"],
          f"{result} now={selection()} before={state['selection_before']}")


def after_scale(reply):
    check("scale_setup", reply.get("ok") and round3(bpy.data.objects["U1"].scale) == [2.0, 2.0, 2.0], reply.get("error"))
    state["verts_scaled"] = world_verts("U1")


def after_apply_request(reply):
    r = reply.get("result") or {}
    check("apply_waits_for_person", reply.get("ok") and r.get("status") == "awaiting_confirmation"
          and round3(bpy.data.objects["U1"].scale) == [2.0, 2.0, 2.0], reply.get("error") or r.get("status"))
    state["request_id"] = r.get("request_id")
    waiting = [q.id for q in state["pending"].waiting()]
    check("request_listed_for_panel", state["request_id"] in waiting, waiting)
    with window_override():
        op = sorted(bpy.ops.bsa.request_confirm(request_id=state["request_id"] or ""))
    obj = bpy.data.objects["U1"]
    # The operator, not a click: buttons are never pressed in this test.
    check("confirm_operator_applies", op == ["FINISHED"] and round3(obj.scale) == [1.0, 1.0, 1.0]
          and world_verts("U1") == state["verts_scaled"], f"{op} scale={round3(obj.scale)}")
    result = undo()
    obj = bpy.data.objects["U1"]
    check("undo_apply_transform", round3(obj.scale) == [2.0, 2.0, 2.0] and world_verts("U1") == state["verts_scaled"],
          f"{result} scale={round3(obj.scale)}")


def after_status(reply):
    status = (reply.get("result") or {}).get("status")
    check("status_reports_executed", reply.get("ok") and status == "executed", reply.get("error") or status)


def after_rename(reply):
    check("rename_from_timer", reply.get("ok") and "U2" in bpy.data.objects and "U1" not in bpy.data.objects,
          reply.get("error"))
    result = undo()
    check("undo_rename", "U1" in bpy.data.objects and "U2" not in bpy.data.objects, result)


def after_duplicate(reply):
    ok = reply.get("ok") and "U1 copy" in bpy.data.objects
    separate = ok and bpy.data.objects["U1 copy"].data != bpy.data.objects["U1"].data
    check("duplicate_from_timer", ok and separate, reply.get("error"))
    result = undo()
    check("undo_duplicate", "U1 copy" not in bpy.data.objects and "U1" in bpy.data.objects, result)


def after_collection(reply):
    check("create_collection_from_timer", reply.get("ok") and "Product" in bpy.data.collections, reply.get("error"))
    result = undo()
    check("undo_create_collection", "Product" not in bpy.data.collections, result)


def after_collection_again(reply):
    check("create_collection_again", reply.get("ok") and "Product" in bpy.data.collections, reply.get("error"))


def after_collection_rename(reply):
    check("rename_collection_from_timer", reply.get("ok") and "Products" in bpy.data.collections, reply.get("error"))
    result = undo()
    check("undo_rename_collection", "Product" in bpy.data.collections and "Products" not in bpy.data.collections,
          result)
    state["u1_collections"] = sorted(c.name for c in bpy.data.objects["U1"].users_collection)


def after_move(reply):
    now = sorted(c.name for c in bpy.data.objects["U1"].users_collection)
    check("move_to_collection_from_timer", reply.get("ok") and now == ["Product"], reply.get("error") or now)
    result = undo()
    back = sorted(c.name for c in bpy.data.objects["U1"].users_collection)
    check("undo_move_to_collection", back == state["u1_collections"], f"{result} now={back} before={state['u1_collections']}")


def after_delete_request(reply):
    r = reply.get("result") or {}
    check("delete_waits_for_person", reply.get("ok") and r.get("status") == "awaiting_confirmation"
          and "U1" in bpy.data.objects, reply.get("error") or r.get("status"))
    with window_override():
        op = sorted(bpy.ops.bsa.request_confirm(request_id=r.get("request_id") or ""))
    check("confirm_operator_deletes", op == ["FINISHED"] and "U1" not in bpy.data.objects, op)
    result = undo()
    check("undo_delete", "U1" in bpy.data.objects, result)


def paint_roughness():
    mat = bpy.data.materials.get("Paint")
    return round(mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value, 4) if mat else None


def u1_slots_and_faces():
    obj = bpy.data.objects["U1"]
    indices = [0] * len(obj.data.polygons)
    obj.data.polygons.foreach_get("material_index", indices)
    return [s.material.name if s.material else None for s in obj.material_slots], indices


def after_material(reply):
    check("create_material_from_timer", reply.get("ok") and paint_roughness() == 0.3, reply.get("error"))
    result = undo()
    check("undo_create_material", "Paint" not in bpy.data.materials, result)


def after_material_again(reply):
    check("create_material_again", reply.get("ok") and paint_roughness() == 0.3, reply.get("error"))


def after_material_update(reply):
    check("update_material_from_timer", reply.get("ok") and paint_roughness() == 0.8, reply.get("error"))
    result = undo()
    check("undo_update_material", paint_roughness() == 0.3, f"{result} roughness={paint_roughness()}")
    # Set up U1 with two materials and its faces split between them, as one undo step of its own, so the
    # replace_all step below can show that one Ctrl+Z brings back both the slots and the face assignment.
    mesh = bpy.data.objects["U1"].data
    mesh.materials.append(bpy.data.materials["Paint"])
    mesh.materials.append(bpy.data.materials.new("Other"))
    mesh.polygons.foreach_set("material_index", [0, 1, 0, 1, 0, 1])
    mesh.update()
    with window_override():
        bpy.ops.ed.undo_push(message="GUI test: two materials on U1")
    state["u1_before"] = u1_slots_and_faces()


def after_material_assign(reply):
    now = u1_slots_and_faces()
    check("assign_material_from_timer", reply.get("ok") and now == (["Paint"], [0] * 6), reply.get("error") or now)
    result = undo()
    back = u1_slots_and_faces()
    check("undo_assign_material", back == state["u1_before"], f"{result} now={back} before={state['u1_before']}")


def shot():
    obj = bpy.data.objects.get("Shot")
    return obj, (obj.data if obj else None)


def lamp_power():
    obj = bpy.data.objects.get("Lamp")
    return round(obj.data.energy, 3) if obj else None


def after_camera(reply):
    obj, cam = shot()
    check("create_camera_from_timer", reply.get("ok") and obj is not None and round(cam.lens, 3) == 85,
          reply.get("error"))
    result = undo()
    check("undo_create_camera", "Shot" not in bpy.data.objects, result)


def after_camera_again(reply):
    check("create_camera_again", reply.get("ok") and shot()[0] is not None, reply.get("error"))


def after_camera_set(reply):
    obj, cam = shot()
    scene_cam = bpy.context.scene.camera.name if bpy.context.scene.camera else None
    check("set_camera_from_timer", reply.get("ok") and round(cam.lens, 3) == 50 and scene_cam == "Shot",
          reply.get("error") or scene_cam)
    result = undo()
    obj, cam = shot()
    scene_cam = bpy.context.scene.camera.name if bpy.context.scene.camera else None
    check("undo_set_camera", round(cam.lens, 3) == 85 and scene_cam == "Camera", f"{result} scene camera={scene_cam}")


def after_camera_ortho(reply):
    obj, cam = shot()
    check("set_camera_orthographic", reply.get("ok") and cam.type == "ORTHO" and round(cam.ortho_scale, 3) == 3,
          reply.get("error"))
    state["shot_before"] = ([round(v, 4) for row in obj.matrix_world for v in row], round(cam.ortho_scale, 4))


def shot_state():
    obj, cam = shot()
    return [round(v, 4) for row in obj.matrix_world for v in row], round(cam.ortho_scale, 4)


def after_camera_frame(reply):
    now = shot_state()
    check("frame_camera_from_timer", reply.get("ok") and now != state["shot_before"]
          and now[1] != state["shot_before"][1], reply.get("error") or now[1])
    result = undo()
    back = shot_state()
    check("undo_frame_camera", back == state["shot_before"], f"{result} ortho_scale={back[1]}")


def after_light(reply):
    check("create_light_from_timer", reply.get("ok") and lamp_power() == 500, reply.get("error"))
    result = undo()
    check("undo_create_light", "Lamp" not in bpy.data.objects, result)


def after_light_again(reply):
    check("create_light_again", reply.get("ok") and lamp_power() == 500, reply.get("error"))


def after_light_update(reply):
    check("update_light_from_timer", reply.get("ok") and lamp_power() == 800, reply.get("error"))
    result = undo()
    check("undo_update_light", lamp_power() == 500, f"{result} power={lamp_power()}")


THREE = ("Key Light", "Fill Light", "Rim Light")


def after_three_point(reply):
    check("three_point_from_timer", reply.get("ok") and all(n in bpy.data.objects for n in THREE), reply.get("error"))
    result = undo()
    check("undo_three_point", not any(n in bpy.data.objects for n in THREE), result)
    state["walk"] = [snapshot()]  # the scene before the perfume workflow below


# --- a whole workflow, then undone step by step and redone (one Ctrl+Z per tool call, none for a refusal) ---

def snapshot():
    """Everything the workflow touches; objects are looked up fresh (undo replaces Blender's data)."""
    def r(values):
        return tuple(round(v, 5) for v in values)

    objects = {}
    for o in bpy.data.objects:
        extra = (round(o.data.energy, 4) if o.type == "LIGHT" else round(o.data.lens, 4) if o.type == "CAMERA"
                 else len(o.data.vertices) if o.type == "MESH" else None)
        objects[o.name] = (o.type, r(o.location), r(o.rotation_euler), r(o.scale), r(o.dimensions),
                           tuple(s.material.name if s.material else None for s in o.material_slots),
                           tuple(sorted(c.name for c in o.users_collection)), extra)
    scene = bpy.context.scene
    return {"objects": objects, "collections": sorted(bpy.data.collections.keys()),
            "materials": sorted(bpy.data.materials.keys()), "camera": scene.camera.name if scene.camera else None}


def redo():
    with window_override():
        return sorted(bpy.ops.ed.redo())


def after_walk_step(reply):
    check(f"walk_{len(state['walk'])}_ok", reply.get("ok"), reply.get("error"))
    state["walk"].append(snapshot())


def after_walk_apply(reply):
    rid = (reply.get("result") or {}).get("request_id") or ""
    with window_override():
        op = sorted(bpy.ops.bsa.request_confirm(request_id=rid))  # the Confirm button's operator
    check("walk_apply_confirmed", op == ["FINISHED"] and round(bpy.data.objects["P Cap"].scale[2], 4) == 1, op)
    state["walk"].append(snapshot())


def after_walk_refused(reply):
    check("walk_refusal_changes_nothing", not reply.get("ok") and snapshot() == state["walk"][-1], reply)


def after_walk(reply):
    snaps = state["walk"]
    steps = len(snaps) - 1
    limit = bpy.context.preferences.edit.undo_steps
    check("walk_fits_undo_limit", limit >= steps, f"{steps} steps, undo_steps={limit}")
    back = [undo() == ["FINISHED"] and snapshot() == snaps[steps - i] for i in range(1, steps + 1)]
    check("walk_undo_each_step", all(back), back)  # the refusal added no step: undo i lands on snapshot i-1
    forward = [redo() == ["FINISHED"] and snapshot() == snaps[i] for i in range(1, steps + 1)]
    check("walk_redo_each_step", all(forward), forward)


PARTS = ["P Body", "P Neck", "P Cap"]
WALK = [
    ("p_create", "object.create", {"objects": [
        {"type": "cube", "name": "P Body", "dimensions": [0.06, 0.035, 0.075], "location": [5, 0, 0.0375]},
        {"type": "cylinder", "name": "P Neck", "dimensions": [0.014, 0.014, 0.01], "location": [5, 0, 0.08]}]},
     after_walk_step),
    ("p_cap", "object.duplicate", {"name": "P Neck", "new_name": "P Cap", "offset": [0, 0, 0.02]}, after_walk_step),
    ("p_cap_scale", "object.transform", {"name": "P Cap", "scale": [1.7142857, 1.7142857, 3]}, after_walk_step),
    ("p_cap_apply", "object.apply_transform", {"name": "P Cap", "location": False}, after_walk_apply),
    ("p_rename", "object.rename", {"name": "P Body", "new_name": "P Bottle Body"}, after_walk_step),
    ("p_rename_back", "object.rename", {"name": "P Bottle Body", "new_name": "P Body"}, after_walk_step),
    ("p_collection", "collection.create", {"name": "P Bottle"}, after_walk_step),
    ("p_move", "collection.move_objects", {"names": PARTS, "collection": "P Bottle"}, after_walk_step),
    ("p_material", "material.create", {"name": "P Glass", "base_color": "#E8F4F8", "alpha": 0.25}, after_walk_step),
    ("p_assign", "material.assign", {"material": "P Glass", "objects": ["P Body"]}, after_walk_step),
    ("p_refused", "material.assign", {"material": "P Glass", "objects": ["P Neck", "Nope"]}, after_walk_refused),
    ("p_update", "material.update", {"name": "P Glass", "roughness": 0.1}, after_walk_step),
    ("p_camera", "camera.create", {"name": "P Cam", "lens_mm": 85}, after_walk_step),
    ("p_frame", "camera.frame", {"objects": PARTS, "camera": "P Cam", "view": "hero"}, after_walk_step),
    ("p_scene_camera", "camera.set", {"name": "P Cam", "make_scene_camera": True}, after_walk_step),
    ("p_lights", "light.three_point", {"objects": PARTS, "camera": "P Cam", "name_prefix": "P "}, after_walk_step),
    ("p_accent", "light.create", {"name": "P Accent", "type": "spot", "location": [5.2, -0.2, 0.3],
                                  "target": "P Cap", "power": 2}, after_walk_step),
    ("p_dim", "light.update", {"name": "P Accent", "power": 1}, after_walk_step),
    ("p_walk", "ping", {}, after_walk),
]


# --- an object a person is editing in Edit Mode: apply_transform refused, delete_objects confirmed and undone ---

def view3d_override():
    w = bpy.context.window_manager.windows[0]
    area = next(a for a in w.screen.areas if a.type == "VIEW_3D")
    return bpy.context.temp_override(window=w, area=area, region=next(r for r in area.regions if r.type == "WINDOW"))


def live_verts(name):
    """World vertices of the geometry the person sees: the edit mesh while in Edit Mode."""
    obj = bpy.data.objects[name]
    verts = bmesh.from_edit_mesh(obj.data).verts if obj.mode == "EDIT" else obj.data.vertices
    return [tuple(round(c, 4) for c in obj.matrix_world @ v.co) for v in verts]


def gui_edit_vertex():
    """Test-only command: what a person does by hand. Tab into Edit Mode on U1 and move one vertex up 25 cm."""
    vl = bpy.context.view_layer
    obj = bpy.data.objects["U1"]
    for o in vl.objects:
        o.select_set(o == obj)
    vl.objects.active = obj
    with view3d_override():
        bpy.ops.object.mode_set(mode="EDIT")
    unmoved = live_verts("U1")
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.z += 0.25
    bmesh.update_edit_mesh(obj.data)
    with view3d_override():
        bpy.ops.ed.undo_push(message="GUI test: move one vertex in Edit Mode")
    return {"mode": obj.mode, "unmoved": unmoved}


def edit_state():
    obj = bpy.data.objects.get("U1")
    return None if obj is None else (obj.mode, round3(obj.scale), live_verts("U1"))


def after_edit_vertex(reply):
    r = reply.get("result") or {}
    state["edit_unmoved"] = [tuple(v) for v in r.get("unmoved") or []]
    state["edit_moved"] = edit_state()
    moved = state["edit_moved"]
    check("edit_mode_setup", reply.get("ok") and moved[0] == "EDIT" and moved[2] != state["edit_unmoved"]
          and moved[1] == [2.0, 2.0, 2.0], reply.get("error") or moved[:2])


def after_edit_apply(reply):
    message = (reply.get("error") or {}).get("message", "")
    check("edit_mode_apply_refused", not reply.get("ok") and "only works in Object Mode" in message, reply)
    check("edit_mode_apply_changed_nothing", edit_state() == state["edit_moved"] and not state["pending"].waiting(),
          edit_state()[:2])


def after_edit_delete(reply):
    r = reply.get("result") or {}
    check("edit_mode_delete_waits", reply.get("ok") and r.get("status") == "awaiting_confirmation",
          reply.get("error") or r.get("status"))
    with window_override():
        op = sorted(bpy.ops.bsa.request_confirm(request_id=r.get("request_id") or ""))
    check("edit_mode_delete_confirmed", op == ["FINISHED"] and "U1" not in bpy.data.objects, op)
    result = undo()
    check("edit_mode_undo_delete_restores_edits", edit_state() == state["edit_moved"],
          f"{result} {(edit_state() or ['U1 missing'])[:2]}")
    # The refused apply added no undo step: the next Ctrl+Z takes back the person's own vertex move.
    result = undo()
    now = edit_state()
    check("edit_mode_refusal_added_no_undo_step", now is not None and now[2] == state["edit_unmoved"],
          f"{result} {(now or ['U1 missing'])[:2]}")


EDIT_MODE = [
    ("edit_vertex", "test.gui_edit_vertex", {}, after_edit_vertex),
    ("edit_apply", "object.apply_transform", {"name": "U1", "location": False}, after_edit_apply),
    ("edit_delete", "object.delete", {"names": ["U1"]}, after_edit_delete),
]


def after_wrong_password(reply):
    check("wrong_password_refused", reply.get("error", {}).get("type") == "AuthError", reply)


STEPS = [
    ("ping", "ping", {}, None),
    ("probe", "test.gui_probe", {}, after_probe),
    ("create", "object.create", {"objects": [{"type": "cube", "name": "U1", "dimensions": [1, 2, 0.5]}]}, after_create),
    ("create_again", "object.create", {"objects": [{"type": "cube", "name": "U1", "dimensions": [1, 2, 0.5]}]},
     after_create_again),
    ("create_two", "object.create", {"objects": [{"type": "uv_sphere", "name": "M1"}, {"type": "cone", "name": "M2"}]},
     after_create_two),
    ("transform", "object.transform", {"name": "U1", "location": [0.2, 0, 0], "rotation_deg": [0, 0, 45]},
     after_transform),
    ("select", "object.select", {"names": ["U1"], "active": "U1"}, after_select),
    ("scale", "object.transform", {"name": "U1", "scale": 2}, after_scale),
    ("apply", "object.apply_transform", {"name": "U1"}, after_apply_request),
    ("status", "request.status", None, after_status),  # params filled in from the apply step
    ("rename", "object.rename", {"name": "U1", "new_name": "U2"}, after_rename),
    ("duplicate", "object.duplicate", {"name": "U1", "new_name": "U1 copy", "offset": [1, 0, 0]}, after_duplicate),
    ("collection", "collection.create", {"name": "Product"}, after_collection),
    ("collection_again", "collection.create", {"name": "Product"}, after_collection_again),
    ("collection_rename", "collection.rename", {"name": "Product", "new_name": "Products"}, after_collection_rename),
    ("move", "collection.move_objects", {"names": ["U1"], "collection": "Product"}, after_move),
    ("delete", "object.delete", {"names": ["U1"]}, after_delete_request),
    ("material", "material.create", {"name": "Paint", "base_color": "#FF0000", "roughness": 0.3}, after_material),
    ("material_again", "material.create", {"name": "Paint", "base_color": "#FF0000", "roughness": 0.3},
     after_material_again),
    ("material_update", "material.update", {"name": "Paint", "roughness": 0.8}, after_material_update),
    ("material_assign", "material.assign", {"material": "Paint", "objects": ["U1"], "mode": "replace_all"},
     after_material_assign),
    ("camera", "camera.create", {"name": "Shot", "lens_mm": 85}, after_camera),
    ("camera_again", "camera.create", {"name": "Shot", "lens_mm": 85}, after_camera_again),
    ("camera_set", "camera.set", {"name": "Shot", "lens_mm": 50, "make_scene_camera": True}, after_camera_set),
    ("camera_ortho", "camera.set", {"name": "Shot", "type": "orthographic", "ortho_scale": 3}, after_camera_ortho),
    ("camera_frame", "camera.frame", {"objects": ["U1"], "camera": "Shot", "view": "three_quarter"},
     after_camera_frame),
    ("light", "light.create", {"name": "Lamp", "type": "spot", "power": 500, "location": [2, -2, 3], "target": "U1"},
     after_light),
    ("light_again", "light.create", {"name": "Lamp", "type": "spot", "power": 500, "location": [2, -2, 3],
                                     "target": "U1"}, after_light_again),
    ("light_update", "light.update", {"name": "Lamp", "power": 800, "spot_size_deg": 30}, after_light_update),
    ("three_point", "light.three_point", {"objects": ["U1"], "camera": "Shot"}, after_three_point),
    *WALK,
    ("inspect", "scene.inspect", {"include_objects": False}, None),
    *EDIT_MODE,
    ("wrong_password", "ping", {}, after_wrong_password),
]


# --- client thread: talks to the add-on like the MCP server does ---

def send(cmd, params, token):
    with socket.create_connection(("127.0.0.1", state["port"]), timeout=30) as s, s.makefile("rb") as f:
        s.sendall((json.dumps({"id": cmd, "cmd": cmd, "params": params, "token": token}) + "\n").encode())
        line = f.readline()
    if not line:
        raise ConnectionError("server closed the connection")
    return json.loads(line)


def client():
    try:
        for label, cmd, params, after in STEPS:
            if label == "status":
                params = {"request_id": state.get("request_id") or ""}
            token = "not-the-password" if label == "wrong_password" else state["token"]
            replies[label] = send(cmd, params, token)
            if after:
                done = threading.Event()
                main_jobs.put((label, after, replies[label], done))
                if not done.wait(60):
                    raise TimeoutError(f"main thread did not run the check after {label!r}")
    except Exception as exc:
        client_errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        client_done.set()


# --- main-thread timers ---

def run_main_jobs():
    while True:
        try:
            label, after, reply, done = main_jobs.get_nowait()
        except queue.Empty:
            break
        try:
            after(reply)
        except Exception:
            check(f"check_after_{label}", False, traceback.format_exc(limit=4))
        done.set()
    if client_done.is_set() and main_jobs.empty():
        evaluate()
        finish()
    return 0.05


def evaluate():
    check("client_ran_every_step", len(replies) == len(STEPS) and not client_errors,
          client_errors or f"{len(replies)}/{len(STEPS)} steps")
    pong = replies.get("ping", {}).get("result") or {}
    check("ping_through_timer", pong.get("pong") and pong.get("background") is False and pong.get("protocol") == 2)
    count = (replies.get("inspect", {}).get("result") or {}).get("object_count")
    # Cube, Camera, Light, U1, Shot, Lamp + the redone workflow: 3 bottle parts, P Cam, 3 lights, P Accent
    check("inspect_after_all_steps", count == 14, f"object_count={count}")
    srv_module = state["server"]
    stop = bpy.ops.bsa.server_stop()
    check("stop_operator", stop == {"FINISHED"} and srv_module.current() is None
          and not bpy.app.timers.is_registered(srv_module._tick), stop)


def watchdog():
    check("finished_in_time", False, f"not finished within {WATCHDOG_SECONDS} s; errors: {client_errors}")
    finish()


# --- startup script: runs once, before Blender's event loop starts ---

try:
    results["info"]["blender"] = bpy.app.version_string
    try:
        import gpu
        results["info"]["gpu"] = f"{gpu.platform.backend_type_get()} / {gpu.platform.renderer_get()}"
    except Exception as exc:
        results["info"]["gpu"] = f"unknown ({type(exc).__name__})"
    check("real_window_not_background", not bpy.app.background)
    check("addon_enabled", addon_utils.enable(MODULE, default_set=True) is not None)
    commands = importlib.import_module(MODULE + ".commands")
    auth = importlib.import_module(MODULE + ".auth")
    state["server"] = importlib.import_module(MODULE + ".server")
    state["pending"] = importlib.import_module(MODULE + ".pending")
    commands.COMMANDS["test.gui_probe"] = gui_probe
    commands.COMMANDS["test.gui_edit_vertex"] = gui_edit_vertex
    check("password_file_is_temporary", str(auth.token_path()) == os.environ.get("BSA_TOKEN_FILE"))
    prefs = bpy.context.preferences.addons[MODULE].preferences
    with socket.create_server(("127.0.0.1", 0)) as free:
        prefs.port = free.getsockname()[1]  # never the real default 9880
    state["port"] = prefs.port
    check("start_operator", bpy.ops.bsa.server_start() == {"FINISHED"})
    check("timer_registered", bpy.app.timers.is_registered(state["server"]._tick))
    state["token"] = auth.read_token()
    check("password_created", bool(state["token"]))
    threading.Thread(target=client, daemon=True).start()
    bpy.app.timers.register(run_main_jobs, first_interval=0.05)
    bpy.app.timers.register(watchdog, first_interval=WATCHDOG_SECONDS)
    state["script_done"] = True
except Exception:
    check("harness_setup", False, traceback.format_exc(limit=5))
    finish()
