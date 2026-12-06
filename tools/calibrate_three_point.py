# SPDX-License-Identifier: GPL-3.0-or-later
"""Calibration render for create_three_point_lighting. Runs in a throwaway Blender (factory settings); writes
renders to OUT_DIR and prints the measurements. Not part of the add-on or the test suites.

    blender --background --factory-startup --python tools/calibrate_three_point.py -- addon OUT_DIR

Environment: ENGINE (CYCLES or BLENDER_EEVEE, default CYCLES), SAMPLES (default 64), SCALE (multiplies the
scene's size, default 1: a 7 x 20 cm light-grey bottle on a grey floor, hero view at 85 mm).

Measured on the bottle: mean linear luminance of its key side and fill side, the share of clipped display pixels,
the mean display value, whether any light is inside the frame, and, with only the rim light on, the brightness of
the bottle's far edge against its middle.
"""

import os
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

ARGS = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, ARGS[0])
from blender_studio_assistant.commands import dispatch  # noqa: E402

OUT = ARGS[1]
ENGINE = os.environ.get("ENGINE", "CYCLES")
SAMPLES = int(os.environ.get("SAMPLES", "64"))
K = float(os.environ.get("SCALE", "1"))


def run(cmd, **params):
    result, error = dispatch(cmd, params)
    if error:
        raise RuntimeError(f"{cmd}: {error}")
    return result


scene = bpy.context.scene
bpy.data.objects.remove(bpy.data.objects["Cube"])
bpy.data.objects["Light"].hide_render = True  # the factory 1000 W light would swamp a 20 cm product
run("object.create", objects=[{"type": "cylinder", "name": "Bottle", "dimensions": [0.07 * K, 0.07 * K, 0.2 * K],
                               "location": [0, 0, 0.1 * K]},
                              {"type": "plane", "name": "Floor", "dimensions": [3 * K, 3 * K, 0]}])
run("material.create", name="White Plastic", base_color="#D8D8D8", roughness=0.35)
run("material.create", name="Grey Floor", base_color="#7A7A7A", roughness=0.8)
run("material.assign", material="White Plastic", objects=["Bottle"])
run("material.assign", material="Grey Floor", objects=["Floor"])
run("camera.set", clip_end=1000)
run("camera.frame", objects=["Bottle"], view="hero", lens_mm=85, margin=0.15)
lights = run("light.three_point", objects=["Bottle"])

scene.render.engine = ENGINE
if ENGINE == "CYCLES":
    scene.cycles.device = "CPU"
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = False
else:
    scene.eevee.taa_render_samples = SAMPLES
scene.render.resolution_x, scene.render.resolution_y = 480, 270
scene.render.resolution_percentage = 100
info = {"engine": ENGINE, "blender": bpy.app.version_string, "view_transform": scene.view_settings.view_transform,
        "world_color": [round(c, 4) for c in scene.world.color],
        "lights": [(l["name"], round(l["power"], 4), l["size"], l.get("size_y")) for l in lights["lights"]],
        "radius_m": lights["target_radius_m"], "warnings": lights["warnings"]}

cam = scene.camera
bottle = bpy.data.objects["Bottle"]
proj = [world_to_camera_view(scene, cam, bottle.matrix_world @ Vector(c)) for c in bottle.bound_box]
x0, x1 = min(p.x for p in proj), max(p.x for p in proj)
y0, y1 = min(p.y for p in proj), max(p.y for p in proj)
info["lights_in_frame"] = []
for light in lights["lights"]:
    p = world_to_camera_view(scene, cam, bpy.data.objects[light["name"]].matrix_world.translation)
    if 0 <= p.x <= 1 and 0 <= p.y <= 1 and p.z > 0:
        info["lights_in_frame"].append(light["name"])


def render(tag):
    bpy.ops.render.render()
    paths = {}
    for ext, fmt in (("png", "PNG"), ("exr", "OPEN_EXR")):
        scene.render.image_settings.file_format = fmt
        paths[ext] = os.path.join(OUT, f"{tag}.{ext}")
        bpy.data.images["Render Result"].save_render(paths[ext])
    return paths


def pixels(path):
    img = bpy.data.images.load(path)
    w, h = img.size
    px = list(img.pixels)
    bpy.data.images.remove(img)
    return w, h, px


def region(paths, x_from, x_to):
    """(mean linear luminance, clipped share, mean display value) in a vertical slice of the bottle's box."""
    w, h, lin = pixels(paths["exr"])
    _, _, disp = pixels(paths["png"])
    ya, yb = int((y0 + 0.1 * (y1 - y0)) * h), int((y1 - 0.1 * (y1 - y0)) * h)
    xa, xb = int((x0 + x_from * (x1 - x0)) * w), int((x0 + x_to * (x1 - x0)) * w)
    lum = clipped = shown = n = 0
    for y in range(ya, yb):
        for x in range(xa, xb):
            i = (y * w + x) * 4
            lum += 0.2126 * lin[i] + 0.7152 * lin[i + 1] + 0.0722 * lin[i + 2]
            clipped += max(disp[i:i + 3]) >= 0.99
            shown += max(disp[i:i + 3])
            n += 1
    n = max(n, 1)
    return lum / n, clipped / n, shown / n


full = render(f"{ENGINE.lower()}_full")
key_side, fill_side, whole = region(full, 0.15, 0.45), region(full, 0.55, 0.85), region(full, 0.0, 1.0)
info["full"] = {"key_side_lum": round(key_side[0], 4), "fill_side_lum": round(fill_side[0], 4),
                "key_to_fill": round(key_side[0] / max(fill_side[0], 1e-9), 2), "clipped_share": round(whole[1], 4),
                "mean_display_value": round(whole[2], 3)}
for name in ("Key Light", "Fill Light"):
    bpy.data.objects[name].hide_render = True
rim = render(f"{ENGINE.lower()}_rim_only")
info["rim_only"] = {"edge_lum": round(region(rim, 0.85, 1.0)[0], 4), "middle_lum": round(region(rim, 0.4, 0.6)[0], 4)}
print("CALIBRATION", info)
