# SPDX-License-Identifier: GPL-3.0-or-later
"""Make the images in docs/images from the scene the perfume-bottle end-to-end test builds through MCP calls.

    python tools/docs_visuals.py "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe" perfume_bottle.blend

perfume_bottle.blend is what tests/e2e/test_perfume_bottle.py saves when BSA_DEMO_OUT is set (docs/DEMO_PERFUME_BOTTLE.md).

1. docs/images/perfume-bottle.jpg: that scene rendered with Cycles (CPU, 128 samples, denoised, 1280 x 720). Only
   the render settings differ from the test's quick renders; the scene is unchanged.
2. docs/images/studio-assistant-panel.png: a real Blender window (a throwaway profile with the add-on installed
   from this repository, a temporary shared password and a free port) showing that scene, the Studio Assistant
   panel, and a delete request waiting for a person to Confirm. A Blender window opens for a few seconds. It uses
   port 9880 when that is free, else another free port.

Neither image may say whose computer made it. Blender writes render metadata into the files it saves, among them
the full path of the .blend (for example C:/Users/<name>/AppData/...), so the render turns every metadata item
off, and both images are then stripped (tools/image_metadata.py) and checked; the script fails if anything is left.
"""

import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "images"
sys.path.insert(0, str(ROOT / "tests"))
from run_blender_tests import install_addon  # noqa: E402

from image_metadata import find_leaks, strip  # noqa: E402

RENDER = """
import bpy
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 128
scene.cycles.use_denoising = True
scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 1280, 720, 100
scene.render.image_settings.file_format = "JPEG"
scene.render.image_settings.quality = 90
for prop in scene.render.bl_rna.properties:  # no render metadata (file path, date, ...) in the image file
    if prop.identifier.startswith("use_stamp") and not prop.is_readonly:
        setattr(scene.render, prop.identifier, False)
if {quick}:  # a tiny, fast render for the tests
    scene.render.resolution_percentage, scene.cycles.samples, scene.cycles.use_denoising = 5, 1, False
scene.render.filepath = {out!r}
bpy.ops.render.render(write_still=True)
"""

PANEL = """
import importlib, os, bpy, addon_utils
MODULE = "bl_ext.user_default.blender_studio_assistant"
OUT = {out!r}
addon_utils.enable(MODULE, default_set=True)
bpy.context.preferences.addons[MODULE].preferences.port = {port}

def window():
    return bpy.context.window_manager.windows[0]

def regions(name):
    win = window()
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    return win, area, next(r for r in area.regions if r.type == name)

def setup():
    win, area, view = regions("WINDOW")
    space = area.spaces.active
    space.show_region_ui = True
    space.shading.type = "MATERIAL"
    for obj in bpy.context.view_layer.objects:  # no selection outlines in the picture
        obj.select_set(False)
    with bpy.context.temp_override(window=win, area=area, region=view):
        bpy.ops.view3d.view_camera()
    return None

def sidebar_tab():
    # Scripts cannot pick a sidebar tab, so do what a person does: Ctrl+scroll over the tabs
    # (Item, Tool, View, Animation, Studio Assistant). Needs --enable-event-simulate.
    win, area, ui = regions("UI")
    x, y = ui.x + ui.width - 8, ui.y + ui.height // 2  # the tab strip at the sidebar's right edge, not a field
    win.event_simulate(type="MOUSEMOVE", value="NOTHING", x=x, y=y)
    for _ in range(4):
        win.event_simulate(type="WHEELDOWNMOUSE", value="PRESS", x=x, y=y, ctrl=True)
    _, _, view = regions("WINDOW")
    win.event_simulate(type="MOUSEMOVE", value="NOTHING", x=view.x + view.width // 3, y=view.y + view.height // 2)
    return None

def request():
    with bpy.context.temp_override(window=window()):
        bpy.ops.bsa.server_start()
    commands = importlib.import_module(MODULE + ".commands")
    result, error = commands.dispatch("object.delete", {{"names": ["Accent"]}})
    assert error is None, error
    return None

def shoot():
    with bpy.context.temp_override(window=window()):
        bpy.ops.screen.screenshot(filepath=OUT, check_existing=False)
    os._exit(0)

bpy.app.timers.register(setup, first_interval=2.0)
bpy.app.timers.register(sidebar_tab, first_interval=3.0)
bpy.app.timers.register(request, first_interval=4.0)
bpy.app.timers.register(shoot, first_interval=12.0)
"""


def free_port():
    """The add-on's default 9880 when nothing uses it (so the picture matches the docs), else any free port."""
    for wanted in (9880, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", wanted))
            except OSError:
                continue
            return s.getsockname()[1]


def clean(image):
    """Strip the image's metadata and fail if anything that could identify the computer is left."""
    removed = strip(image)
    leaks = find_leaks(image)
    if leaks:
        raise SystemExit(f"{image}: metadata left after stripping: {leaks}")
    print("wrote", image, f"(removed: {', '.join(removed)})" if removed else "(no metadata to remove)")


def render_still(blender, blend, out, quick=False):
    """Render the scene of `blend` with Cycles to the JPEG `out`, without metadata."""
    subprocess.run([blender, "--background", "--factory-startup", str(blend), "--python-expr",
                    RENDER.format(out=str(out), quick=quick)], check=True)
    clean(out)


def main():
    blender, blend = sys.argv[1], Path(sys.argv[2]).resolve()
    IMAGES.mkdir(parents=True, exist_ok=True)
    render_still(blender, blend, IMAGES / "perfume-bottle.jpg")

    with tempfile.TemporaryDirectory(prefix="bsa-visuals-") as user_dir:
        port = free_port()
        env = {**os.environ, "BLENDER_USER_RESOURCES": user_dir, "BSA_TOKEN_FILE": os.path.join(user_dir, "token")}
        install_addon(blender, env, user_dir)
        # Save preferences once in this throwaway profile, so Blender's first-run setup screen does not cover it.
        subprocess.run([blender, "--background", "--python-expr", "import bpy; bpy.context.preferences.view."
                        "show_splash = False; bpy.ops.wm.save_userpref()"], env=env, check=True)
        script = Path(user_dir) / "panel_shot.py"
        panel_out = IMAGES / "studio-assistant-panel.png"
        script.write_text(PANEL.format(out=str(panel_out), port=port), "utf-8")
        subprocess.run([blender, "--enable-event-simulate", "--window-geometry", "0", "0", "1600", "900",
                        str(blend), "--python", str(script)], env=env, timeout=120, check=True)
        clean(panel_out)


if __name__ == "__main__":
    main()
