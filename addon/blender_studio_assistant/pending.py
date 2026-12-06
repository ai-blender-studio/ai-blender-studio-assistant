# SPDX-License-Identifier: GPL-3.0-or-later
"""Requests that a person must confirm in Blender before they run.

A command that rewrites or removes data does not act: it creates a request holding a summary, a preview and the
action, and returns the request id. The action runs only through the add-on's Confirm operator
(bsa.request_confirm), which the Confirm button calls. No socket command can confirm, so a client of this
add-on cannot approve its own request; socket commands can only read a request's status or cancel it.

Limit, stated honestly: any Python running inside the same Blender (for example another add-on that executes
arbitrary code for an AI) can call the Confirm operator too, and this add-on cannot tell that from a click.
Genuine human confirmation therefore holds only in a Blender session without such code-executing add-ons.

To make that rule enforceable, destructive requests are refused while a known code-running AI add-on is enabled
in this Blender (checked when the request is made and again when it is confirmed). The list covers the add-ons
known to execute arbitrary Python for AI clients; it cannot know about every add-on in existence.

Requests are cancelled when another file is opened (load_pre handler), so a request can never act on a
different project. Everything here runs on Blender's main thread: no locking.
"""

import secrets
import sys
import time

import addon_utils
import bpy
from bpy.app.handlers import persistent

from .commands.base import CommandError

# Add-ons whose servers execute arbitrary Python for AI clients, by the name Blender shows for them.
CODE_RUNNING_ADDONS = {
    "Blender MCP": "ahujasid blender-mcp",
    "MCP": "Blender Lab MCP",
}

EXPIRY_SECONDS = 600  # default lifetime of a request nobody answered; callers usually pass a shorter one
MAX_WAITING = 10
MAX_KEPT = 50  # finished requests kept for status queries

WAITING = "awaiting_confirmation"
HOW_TO_CONFIRM = ("A person must confirm this in Blender: the popup that just appeared, or "
                  "3D Viewport sidebar (N) > Studio Assistant > Confirm. Nothing has changed yet.")


class Request:
    __slots__ = ("id", "summary", "lines", "preview", "action", "deadline", "status", "result", "error")

    def __init__(self, summary, lines, preview, action, expires_in):
        self.id = secrets.token_hex(4)
        self.summary = summary
        self.lines = list(lines)
        self.preview = preview
        self.action = action
        self.deadline = time.monotonic() + expires_in
        self.status = WAITING
        self.result = None
        self.error = None


_requests = {}  # id -> Request, oldest first


def _expire():
    now = time.monotonic()
    for req in _requests.values():
        if req.status == WAITING and now > req.deadline:
            req.status = "expired"
            req.action = None
    finished = [rid for rid, r in _requests.items() if r.status != WAITING]
    for rid in finished[: max(0, len(finished) - MAX_KEPT)]:
        del _requests[rid]


def code_running_addons():
    """Enabled add-ons from CODE_RUNNING_ADDONS (by display name, or Blender Lab's extension id 'mcp'), as
    'description (module)'. Reads state only; changes nothing. This is a policy check, not a security boundary:
    a renamed or unknown code-running add-on is not recognised."""
    shown = {mod.__name__: addon_utils.module_bl_info(mod).get("name") for mod in addon_utils.modules(refresh=False)}
    found = []
    for key in sorted(bpy.context.preferences.addons.keys()):
        name = shown.get(key) or getattr(sys.modules.get(key), "bl_info", {}).get("name")
        if name in CODE_RUNNING_ADDONS:
            found.append(f"{CODE_RUNNING_ADDONS[name]} ({key})")
        elif key.startswith("bl_ext.") and key.endswith(".mcp"):
            found.append(f"Blender Lab MCP ({key})")
    return found


def require_no_code_running_addons():
    found = code_running_addons()
    if found:
        raise CommandError(
            f"refused: add-ons that run arbitrary Python for AI clients are enabled in this Blender: {found}. "
            "They could press Confirm instead of a person, so destructive actions only run in a Blender session "
            "where they are not enabled. Nothing was changed. Safest: start Blender with a separate profile that "
            "has only AI Blender Studio installed (BLENDER_USER_RESOURCES). Disabling them in Edit > Preferences > "
            "Add-ons also works, but if Save & Load > Auto-Save Preferences is on, that change is saved "
            "permanently.")


def create(summary, lines, preview, action, expires_in=None):
    """Register a request; action() runs only through the Confirm operator, before expires_in seconds pass."""
    require_no_code_running_addons()
    _expire()
    if len(waiting()) >= MAX_WAITING:
        raise CommandError(f"{MAX_WAITING} requests are already waiting for confirmation in Blender; "
                           "confirm or cancel them first")
    req = Request(summary, lines, preview, action, EXPIRY_SECONDS if expires_in is None else expires_in)
    _requests[req.id] = req
    _redraw()
    _popup(req)
    return req


def get(request_id):
    _expire()
    return _requests.get(request_id)


def waiting():
    return [r for r in _requests.values() if r.status == WAITING]


def describe(req):
    out = {"request_id": req.id, "status": req.status, "summary": req.summary, "preview": req.preview}
    if req.status == "executed":
        out["result"] = req.result
        out["confirmed_via"] = ("the add-on's Confirm operator: normally the Confirm button in Blender, but any "
                                "Python running in this Blender (for example another add-on) can also trigger it")
    if req.error:
        out["error"] = req.error
    return out


def confirm(request_id):
    """Run a waiting request. Called only by the bsa.request_confirm operator (a button in Blender's UI)."""
    req = get(request_id)
    if req is None or req.status != WAITING:
        raise CommandError(f"request {request_id!r} is not waiting for confirmation")
    action, req.action = req.action, None
    try:
        require_no_code_running_addons()  # again: one may have been enabled while the request waited
        req.result = action()
        req.status = "executed"
    except CommandError as exc:
        req.status, req.error = "failed", str(exc)
    except Exception as exc:  # report, never crash the UI
        req.status, req.error = "failed", f"{type(exc).__name__}: {exc}"
    _redraw()
    return req


def cancel(request_id):
    req = get(request_id)
    if req is None:
        raise CommandError(f"no request {request_id!r}")
    if req.status == WAITING:
        req.status = "cancelled"
        req.action = None
        _redraw()
    return req


def clear():
    """Forget everything (add-on unregister, tests)."""
    _requests.clear()


@persistent
def on_load_pre(*_args):
    """Another file is being opened (or File > New): cancel every waiting request, so none can act on it."""
    for req in waiting():
        req.status = "cancelled"
        req.error = "another file was opened in Blender before anyone confirmed"
        req.action = None


def _redraw():
    wm = bpy.context.window_manager
    for window in getattr(wm, "windows", []):
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _popup(req):
    """Best effort: show Confirm / Cancel right away. The sidebar panel stays the durable place."""
    wm = bpy.context.window_manager
    if bpy.app.background or not getattr(wm, "windows", None):
        return

    def draw(menu, _context):
        col = menu.layout.column()
        col.label(text=req.summary)
        for line in req.lines[:6]:
            col.label(text=line)
        row = col.row()
        row.operator("bsa.request_confirm", text="Confirm", icon="CHECKMARK").request_id = req.id
        row.operator("bsa.request_cancel", text="Cancel", icon="X").request_id = req.id

    try:
        wm.popup_menu(draw, title="AI Blender Studio: confirm this change?", icon="QUESTION")
    except Exception:
        pass
