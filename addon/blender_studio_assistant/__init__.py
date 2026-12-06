# SPDX-License-Identifier: GPL-3.0-or-later
"""AI Blender Studio Assistant: a local server that lets an MCP server run typed studio commands in Blender."""

import bpy

from . import server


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
        self.layout.prop(self, "port")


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


_classes = (BSA_AddonPreferences, BSA_OT_server_start, BSA_OT_server_stop, BSA_PT_panel)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)


def unregister():
    server.stop()
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
