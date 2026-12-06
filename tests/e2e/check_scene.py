# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent check of a saved scene: runs in a fresh Blender that loaded the .blend, measures it with plain bpy
(none of the add-on's code), renders it with one engine and prints one line: BSA_SCENE_CHECK {json}.

    blender --background --factory-startup scene.blend --python tests/e2e/check_scene.py -- OUT_DIR ENGINE PARTS

ENGINE is CYCLES (CPU, 16 samples, no denoiser) or BLENDER_EEVEE (8 samples); PARTS is a '|'-separated list of the
objects the camera should frame. Renders are small (20 % of the scene's resolution) and saved to OUT_DIR.
"""

import json
import math
import os
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Color, Vector

out_dir, engine, parts = sys.argv[sys.argv.index("--") + 1:][:3]
parts = parts.split("|")
scene = bpy.context.scene
depsgraph = bpy.context.evaluated_depsgraph_get()


def r(values, n=6):
    return [round(v, n) for v in values]


def world_box(obj):
    evaluated = obj.evaluated_get(depsgraph)
    points = [evaluated.matrix_world @ Vector(c) for c in evaluated.bound_box]
    return [r([min(p[i] for p in points) for i in range(3)]), r([max(p[i] for p in points) for i in range(3)])]


def principled(mat):
    out = mat.node_tree.get_output_node("ALL") if mat.node_tree else None
    links = out.inputs["Surface"].links if out else ()
    node = links[0].from_node if links else None
    return node if node is not None and node.type == "BSDF_PRINCIPLED" else None


facts = {"blender": bpy.app.version_string, "engine": engine, "file": os.path.basename(bpy.data.filepath),
         "scene_camera": scene.camera.name if scene.camera else None, "objects": {}, "materials": {}, "lights": {}}
for obj in scene.objects:
    info = {"type": obj.type, "collections": sorted(c.name for c in obj.users_collection),
            "materials": [s.material.name if s.material else None for s in obj.material_slots],
            "scale": r(obj.scale), "rotation": r(obj.rotation_euler), "dimensions": r(obj.dimensions)}
    if obj.type == "MESH":
        info["box"] = world_box(obj)
        info["single_user_mesh"] = obj.data.users == 1
    if obj.type == "LIGHT":
        facts["lights"][obj.name] = {"type": obj.data.type, "energy": round(obj.data.energy, 6),
                                     "visible_camera": obj.visible_camera, "hide_render": obj.hide_render}
    facts["objects"][obj.name] = info
for mat in bpy.data.materials:
    node = principled(mat)
    entry = {"users": mat.users}
    if node:
        linear = tuple(node.inputs["Base Color"].default_value)[:3]
        srgb = Color(linear).from_scene_linear_to_srgb()
        entry.update(hex="#" + "".join(f"{round(min(max(c, 0), 1) * 255):02X}" for c in srgb),
                     metallic=round(node.inputs["Metallic"].default_value, 6),
                     roughness=round(node.inputs["Roughness"].default_value, 6),
                     alpha=round(node.inputs["Alpha"].default_value, 6))
    facts["materials"][mat.name] = entry

cam = scene.camera
corners = []
for name in parts:
    evaluated = bpy.data.objects[name].evaluated_get(depsgraph)
    corners += [evaluated.matrix_world @ Vector(c) for c in evaluated.bound_box]
projected = [world_to_camera_view(scene, cam, c) for c in corners]
facts["frame"] = {"camera_type": cam.data.type, "lens": round(cam.data.lens, 6),
                  "x": r([min(p.x for p in projected), max(p.x for p in projected)], 4),
                  "y": r([min(p.y for p in projected), max(p.y for p in projected)], 4),
                  "in_front": all(p.z > 0 for p in projected)}

scene.render.engine = engine
if engine == "CYCLES":
    scene.cycles.device = "CPU"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = False
else:
    scene.eevee.taa_render_samples = 8
scene.render.resolution_percentage = 20
bpy.ops.render.render()
paths = {}
for ext, fmt in (("png", "PNG"), ("exr", "OPEN_EXR")):
    scene.render.image_settings.file_format = fmt
    paths[ext] = os.path.join(out_dir, f"{engine.lower()}.{ext}")
    bpy.data.images["Render Result"].save_render(paths[ext])


def pixels(path):
    img = bpy.data.images.load(path)
    w, h = img.size
    values = list(img.pixels)
    bpy.data.images.remove(img)
    return w, h, values


w, h, linear = pixels(paths["exr"])
_, _, shown = pixels(paths["png"])
x0, x1 = facts["frame"]["x"]
y0, y1 = facts["frame"]["y"]
inside, outside, clipped = [], [], 0
for y in range(h):
    for x in range(w):
        i = (y * w + x) * 4
        value = max(shown[i:i + 3])
        if x0 <= (x + 0.5) / w <= x1 and y0 <= (y + 0.5) / h <= y1:
            inside.append(value)
            clipped += value >= 0.99
        else:
            outside.append(value)
everything = inside + outside
mean = sum(everything) / len(everything)
facts["render"] = {
    "size": [w, h],
    "non_finite": sum(1 for v in linear if not math.isfinite(v)),
    "std": round(math.sqrt(sum((v - mean) ** 2 for v in everything) / len(everything)), 4),
    "bottle_mean": round(sum(inside) / max(len(inside), 1), 4),
    "bottle_std": round(math.sqrt(sum((v - sum(inside) / len(inside)) ** 2 for v in inside) / len(inside)), 4)
    if inside else 0,
    "background_mean": round(sum(outside) / max(len(outside), 1), 4),
    "bottle_clipped_share": round(clipped / max(len(inside), 1), 4),
    "files": [os.path.basename(p) for p in paths.values()],
}
print("BSA_SCENE_CHECK " + json.dumps(facts), flush=True)
