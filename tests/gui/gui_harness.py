# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside a real Blender window, started by tests/run_gui_tests.py (never by hand on a real project).

Proves the path every command takes in a user's Blender: the Start Server operator, the socket thread, and the
bpy.app.timers pump on the main thread; and what a command can do from inside that timer: reach the scene and
view layer, create an object with the data API, select it, and push an undo step that really undoes it.

The probe command below is registered by this test only; it is not part of the add-on.
"""

import importlib
import json
import os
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
WATCHDOG_SECONDS = 90

results = {"checks": {}, "info": {}}
state = {"script_done": False, "port": None, "server": None}
replies, client_errors = [], []
client_done = threading.Event()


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


# --- runs as an add-on command, i.e. inside the timer pump ---

def push_undo():
    """Try a plain undo push, then one with a window override; report what each returned."""
    attempts = {}
    try:
        attempts["plain"] = sorted(bpy.ops.ed.undo_push(message=UNDO_MESSAGE))
    except Exception as exc:
        attempts["plain"] = f"{type(exc).__name__}: {exc}"
    if attempts["plain"] != ["FINISHED"]:
        try:
            with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
                attempts["window_override"] = sorted(bpy.ops.ed.undo_push(message=UNDO_MESSAGE))
        except Exception as exc:
            attempts["window_override"] = f"{type(exc).__name__}: {exc}"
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
    view_layer = ctx.view_layer
    obj.select_set(True, view_layer=view_layer)
    view_layer.objects.active = obj
    found["created"] = obj.name
    found["selected"] = obj.select_get(view_layer=view_layer)
    found["active"] = view_layer.objects.active == obj
    found["undo_push"] = push_undo()
    return found


# --- client thread: talks to the add-on over its socket, like the MCP server does ---

def client():
    requests = [("ping", {}), ("test.gui_probe", {}), ("scene.inspect", {"include_objects": False})]
    try:
        with socket.create_connection(("127.0.0.1", state["port"]), timeout=30) as s, s.makefile("rb") as f:
            for i, (cmd, params) in enumerate(requests):
                s.sendall((json.dumps({"id": i, "cmd": cmd, "params": params}) + "\n").encode())
                line = f.readline()
                if not line:
                    raise ConnectionError("server closed the connection")
                replies.append(json.loads(line))
    except Exception as exc:
        client_errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        client_done.set()


# --- main-thread timers ---

def evaluate():
    by_id = {r.get("id"): r for r in replies}
    check("client_got_all_replies", len(replies) == 3 and not client_errors, client_errors or f"{len(replies)} replies")

    ping = by_id.get(0, {})
    pong = ping.get("result") or {}
    check("ping_through_timer", ping.get("ok") and pong.get("pong") and pong.get("background") is False, ping.get("error"))

    probe = by_id.get(1, {})
    p = probe.get("result") or {}
    results["info"]["probe"] = p
    check("probe_command_ok", probe.get("ok"), probe.get("error"))
    check("ran_from_event_loop_timer", p.get("ran_after_startup_script") is True)
    check("ran_on_main_thread", p.get("main_thread") is True)
    check("context_scene_available", p.get("scene"), p.get("scene"))
    check("context_view_layer_available", p.get("view_layer"), p.get("view_layer"))
    check("data_api_create", p.get("created") == PROBE_NAME, p.get("created"))
    check("select_and_activate", p.get("selected") and p.get("active"))
    check("undo_push_accepted", "FINISHED" in json.dumps(p.get("undo_push")), p.get("undo_push"))

    inspect = by_id.get(2, {})
    count = (inspect.get("result") or {}).get("object_count")
    check("inspect_sees_new_object", inspect.get("ok") and count == 4, f"object_count={count}")

    undo_result = "not attempted: probe object missing"
    if PROBE_NAME in bpy.data.objects:
        with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
            undo_result = sorted(bpy.ops.ed.undo())
    check("undo_removes_created_object", PROBE_NAME not in bpy.data.objects, undo_result)

    srv_module = state["server"]
    stop = bpy.ops.bsa.server_stop()
    check("stop_operator", stop == {"FINISHED"} and srv_module.current() is None
          and not bpy.app.timers.is_registered(srv_module._tick), stop)


def after_client():
    if not client_done.is_set():
        return 0.1
    try:
        evaluate()
    except Exception:
        check("harness_evaluate", False, traceback.format_exc(limit=5))
    finish()


def watchdog():
    check("finished_in_time", False, f"client did not finish within {WATCHDOG_SECONDS} s")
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
    state["server"] = importlib.import_module(MODULE + ".server")
    commands.COMMANDS["test.gui_probe"] = gui_probe
    prefs = bpy.context.preferences.addons[MODULE].preferences
    with socket.create_server(("127.0.0.1", 0)) as free:
        prefs.port = free.getsockname()[1]  # never the real default 9880
    state["port"] = prefs.port
    check("start_operator", bpy.ops.bsa.server_start() == {"FINISHED"})
    check("timer_registered", bpy.app.timers.is_registered(state["server"]._tick))
    threading.Thread(target=client, daemon=True).start()
    bpy.app.timers.register(after_client, first_interval=0.1)
    bpy.app.timers.register(watchdog, first_interval=WATCHDOG_SECONDS)
    state["script_done"] = True
except Exception:
    check("harness_setup", False, traceback.format_exc(limit=5))
    finish()
