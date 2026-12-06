# SPDX-License-Identifier: GPL-3.0-or-later
"""Command registry. A command is a plain function: keyword params in, JSON-safe dict out.

Commands run on Blender's main thread (see server.pump). Raise CommandError for problems the
caller can fix (bad name, bad value); any other exception is reported with its traceback.
"""

import inspect
import tomllib
import traceback
from pathlib import Path

import bpy

from .. import protocol
from .base import CommandError  # first: pending.py (used by objects) imports it
from . import cameras, lights, manage, materials, objects, organize, requests, scene

# The manifest is the add-on's single source of truth for its version.
ADDON_VERSION = tomllib.loads((Path(__file__).parents[1] / "blender_manifest.toml").read_text("utf-8"))["version"]


def ping():
    """Health check; also tells the caller which Blender, add-on and protocol it is talking to."""
    return {
        "pong": True,
        "protocol": protocol.PROTOCOL_VERSION,
        "addon_version": ADDON_VERSION,
        "blender_version": bpy.app.version_string,
        "background": bpy.app.background,
    }


COMMANDS = {
    "ping": ping,
    "scene.inspect": scene.inspect_scene,
    "object.create": objects.create_objects,
    "object.transform": objects.transform_object,
    "object.apply_transform": objects.apply_transform,  # only creates a request; confirmed in Blender's UI
    "object.get": objects.get_object_info,
    "object.select": objects.select_objects,
    "object.rename": manage.rename_object,
    "object.duplicate": manage.duplicate_object,
    "object.delete": manage.delete_objects,  # only creates a request; confirmed in Blender's UI
    "collection.create": organize.create_collection,
    "collection.rename": organize.rename_collection,
    "collection.move_objects": organize.move_to_collection,
    "material.create": materials.create_material,
    "material.update": materials.update_material,
    "material.assign": materials.assign_material,
    "camera.create": cameras.create_camera,
    "camera.set": cameras.set_camera,
    "camera.frame": cameras.frame_camera,
    "light.create": lights.create_light,
    "light.update": lights.update_light,
    "light.three_point": lights.create_three_point_lighting,
    "request.status": requests.request_status,
    "request.cancel": requests.request_cancel,
    # There is intentionally no "request.confirm": see pending.py.
}


def dispatch(cmd, params):
    """Run one command. Returns (result, None) or (None, error_dict); never raises."""
    fn = COMMANDS.get(cmd)
    if fn is None:
        return None, protocol.error_dict(CommandError(f"unknown command {cmd!r}; available: {sorted(COMMANDS)}"))
    try:
        inspect.signature(fn).bind(**params)
    except TypeError as exc:
        return None, protocol.error_dict(CommandError(f"bad params for {cmd!r}: {exc}"))
    try:
        return fn(**params), None
    except CommandError as exc:
        return None, protocol.error_dict(exc)
    except Exception as exc:
        return None, protocol.error_dict(exc, traceback.format_exc())
