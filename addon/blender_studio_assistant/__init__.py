# SPDX-License-Identifier: GPL-3.0-or-later
"""AI Blender Studio Assistant: a local server that lets an MCP server run typed studio commands in Blender."""

import bpy

from . import auth, pending, server


class BSA_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    port: bpy.props.IntProperty(
        name="Port",
        description="Local TCP port the MCP server connects to (127.0.0.1 only)",
        default=server.DEFAULT_PORT,
        min=1024,
        max=65535,
    )

    def draw(self, _context):
        col = self.layout.column()
        col.prop(self, "port")
        box = col.box()
        box.label(text="Shared password (never shown; the MCP server reads the same file):", icon="LOCKED")
        box.label(text=str(auth.token_path()))
        box.operator(BSA_OT_regenerate_token.bl_idname, icon="FILE_REFRESH")


class BSA_OT_server_start(bpy.types.Operator):
    """Start the local server so an MCP client can send commands"""

    bl_idname = "bsa.server_start"
    bl_label = "Start Server"

    def execute(self, context):
        port = context.preferences.addons[__package__].preferences.port
        try:
            srv = server.start(port)
        except OSError as exc:
            self.report({"ERROR"}, f"Could not start on 127.0.0.1:{port}: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Studio Assistant listening on 127.0.0.1:{srv.port}")
        return {"FINISHED"}


class BSA_OT_server_stop(bpy.types.Operator):
    """Stop the local server"""

    bl_idname = "bsa.server_stop"
    bl_label = "Stop Server"

    def execute(self, _context):
        server.stop()
        self.report({"INFO"}, "Studio Assistant stopped")
        return {"FINISHED"}


class BSA_OT_regenerate_token(bpy.types.Operator):
    """Replace the shared password with a new random one. The MCP server picks it up on its next request"""

    bl_idname = "bsa.regenerate_token"
    bl_label = "Regenerate Shared Password"

    def execute(self, _context):
        try:
            token = auth.regenerate()
        except OSError as exc:
            self.report({"ERROR"}, f"Could not write the password file: {exc}")
            return {"CANCELLED"}
        if server.current() is not None:
            server.current().set_token(token)
        self.report({"INFO"}, "Shared password regenerated")
        return {"FINISHED"}


class BSA_OT_request_confirm(bpy.types.Operator):
    """Run this AI request now. Requests from AI Blender Studio's server cannot confirm themselves; note that any
    Python running in this Blender (for example another add-on) could also trigger this"""

    bl_idname = "bsa.request_confirm"
    bl_label = "Confirm"
    bl_options = {"INTERNAL"}

    request_id: bpy.props.StringProperty()

    def execute(self, _context):
        try:
            req = pending.confirm(self.request_id)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if req.status == "executed":
            self.report({"INFO"}, f"Done: {req.summary}")
        else:
            self.report({"ERROR"}, f"Failed: {req.error}")
        return {"FINISHED"}


class BSA_OT_request_cancel(bpy.types.Operator):
    """Reject this AI request; nothing changes"""

    bl_idname = "bsa.request_cancel"
    bl_label = "Cancel"
    bl_options = {"INTERNAL"}

    request_id: bpy.props.StringProperty()

    def execute(self, _context):
        try:
            pending.cancel(self.request_id)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Request cancelled")
        return {"FINISHED"}


def draw_requests(layout):
    """Requests waiting for confirmation, each with Confirm / Cancel (separate so tests can draw it)."""
    waiting = pending.waiting()
    if not waiting:
        return
    box = layout.box()
    box.label(text="AI requests waiting for you", icon="QUESTION")
    for req in waiting:
        col = box.column(align=True)
        col.label(text=req.summary)
        for line in req.lines[:6]:
            col.label(text=line)
        row = col.row(align=True)
        row.operator(BSA_OT_request_confirm.bl_idname, icon="CHECKMARK").request_id = req.id
        row.operator(BSA_OT_request_cancel.bl_idname, icon="X").request_id = req.id


class BSA_PT_panel(bpy.types.Panel):
    bl_label = "Studio Assistant"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Studio Assistant"

    def draw(self, _context):
        srv = server.current()
        col = self.layout.column()
        if srv is None:
            col.label(text="Server stopped", icon="CANCEL")
            col.operator(BSA_OT_server_start.bl_idname, icon="PLAY")
        else:
            col.label(text=f"Listening on 127.0.0.1:{srv.port}", icon="CHECKMARK")
            col.operator(BSA_OT_server_stop.bl_idname, icon="PAUSE")
        draw_requests(col)


_classes = (BSA_AddonPreferences, BSA_OT_server_start, BSA_OT_server_stop, BSA_OT_regenerate_token,
            BSA_OT_request_confirm, BSA_OT_request_cancel, BSA_PT_panel)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    if pending.on_load_pre not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(pending.on_load_pre)


def unregister():
    server.stop()
    if pending.on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(pending.on_load_pre)
    pending.clear()
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
