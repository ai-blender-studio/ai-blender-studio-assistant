# SPDX-License-Identifier: GPL-3.0-or-later
import bpy


class CommandError(Exception):
    """A problem the caller can fix (bad name, bad value). Reported without a traceback."""


def get_scene(name=None):
    """The named scene, or the current one when name is None."""
    if name is None:
        return bpy.context.scene
    scene = bpy.data.scenes.get(name)
    if scene is None:
        raise CommandError(f"no scene named {name!r}; scenes: {[s.name for s in bpy.data.scenes]}")
    return scene
