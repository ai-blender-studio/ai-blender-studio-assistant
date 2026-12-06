# SPDX-License-Identifier: GPL-3.0-or-later
"""Full workflow, end to end: a perfume bottle built only through MCP tool calls.

MCP client -> MCP server (stdio) -> TCP -> add-on in a throwaway Blender (factory settings, temporary folders,
temporary password, free port). The calls are scripted in the order below; this proves the tools complete the
workflow together, not that an AI model would choose these calls by itself.

The two confirmations (deleting the default Cube and Light, applying the cap's scale) are given by test code inside
that Blender, which calls the same function as the Confirm button (see blender_serve.py). One delete is left
unconfirmed on purpose. Every refused call is checked against a full scene snapshot taken before and after it.

At the end Blender records data-block counts and unused data (before saving, because Blender drops unused data
when it saves), saves the throwaway scene, and a fresh Blender reloads it to check dimensions, materials, framing
and lights with plain bpy and to render it with Cycles and with EEVEE (tests/e2e/check_scene.py).

    cd mcp_server
    $env:BLENDER_BIN = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
    $env:BSA_DEMO_OUT = "C:/temp/perfume"      # optional: keep the .blend, renders and call log
    .venv\\Scripts\\python -m unittest discover -s ..\\tests\\e2e -p test_perfume_bottle.py -v

REQUIRE_E2E=1 turns a missing BLENDER_BIN into a failure; REQUIRE_EEVEE=1 does the same for an EEVEE render that
cannot run (without it, that test is reported as skipped with the reason, and CI shows a warning).
"""

import asyncio
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from mcp.client import Client

from harness import BLENDER, HERE, ThrowawayBlender, require_blender, temporary_folder

BODY, NECK, CAP = [0.06, 0.035, 0.075], [0.014, 0.014, 0.01], [0.024, 0.024, 0.03]
PARTS = ["Bottle Body", "Bottle Neck", "Bottle Cap"]
PERSON_CONFIRMS = ["Delete 2 object(s)", "Apply rotation, scale of 'Bottle Cap'"]
MATERIALS = {
    "Glass": {"base_color": "#E8F4F8", "roughness": 0.05, "alpha": 0.25},
    "Gold": {"base_color": "#D4AF37", "metallic": 1, "roughness": 0.2},
    "Cap Black": {"base_color": "#141414", "roughness": 0.35},
    "Studio Grey": {"base_color": "#8A8A8A", "roughness": 0.9},
}
ASSIGN = {"Bottle Body": "Glass", "Bottle Neck": "Gold", "Bottle Cap": "Cap Black", "Backdrop": "Studio Grey"}
EEVEE_REQUIRED = os.environ.get("REQUIRE_EEVEE") == "1"
RENDER_TIMEOUT = 240  # seconds per engine; a hung software-OpenGL render must not block CI


class Recorder:
    """Calls tools, records every call and its result, and snapshots the scene around calls that must be refused."""

    def __init__(self, client):
        self.client, self.calls, self.called = client, [], set()

    async def call(self, label, tool, args=None, expect="ok"):
        r = await self.client.call_tool(tool, args or {})
        self.called.add(tool)
        record = {"label": label, "tool": tool, "args": args or {}, "expect": expect, "is_error": r.is_error,
                  "data": r.structured_content,
                  "text": " ".join(getattr(b, "text", "") for b in r.content)}
        self.calls.append(record)
        return record

    async def snapshot(self):
        r = await self.client.call_tool("inspect_scene", {"include_objects": True})
        self.called.add("inspect_scene")
        d = r.structured_content
        return {k: d[k] for k in ("objects", "collections", "camera", "object_count")}

    async def refused(self, label, tool, args):
        before = await self.snapshot()
        record = await self.call(label, tool, args, expect="refused")
        record["unchanged"] = before == await self.snapshot()
        return record


async def perfume_workflow(rec):
    await rec.call("ping", "ping")
    await rec.call("start", "inspect_scene", {"include_objects": False})
    # 0. clear the default scene: a person confirms in Blender
    await rec.call("delete_defaults", "delete_objects", {"names": ["Cube", "Light"], "wait_seconds": 30})
    # 1. body, neck and a backdrop; Blender picks the first two names, read them from the result
    created = await rec.call("create_parts", "create_objects", {"objects": [
        {"type": "cube", "dimensions": BODY},
        {"type": "cylinder", "dimensions": NECK, "segments": 48},
        {"type": "plane", "name": "Backdrop", "dimensions": [0.6, 0.6, 0]}]})
    body, neck = [o["name"] for o in created["data"]["created"][:2]]
    await rec.call("rename_body", "rename_object", {"name": body, "new_name": "Bottle Body"})
    await rec.call("rename_neck", "rename_object", {"name": neck, "new_name": "Bottle Neck"})
    await rec.refused("duplicate_name", "create_objects", {"objects": [{"type": "cube", "name": "Bottle Body"}]})
    await rec.refused("rename_to_taken_name", "rename_object", {"name": "Bottle Neck", "new_name": "Bottle Body"})
    await rec.refused("negative_size", "create_objects",
                      {"objects": [{"type": "cube", "name": "Bad", "dimensions": [0.1, -0.1, 0.1]}]})
    # 2. position: body on the floor, neck on the body, cap = a copy of the neck, scaled and baked
    await rec.call("place_body", "transform_object", {"name": "Bottle Body", "location": [0, 0, BODY[2] / 2]})
    await rec.call("place_neck", "transform_object",
                   {"name": "Bottle Neck", "location": [0, 0, BODY[2] + NECK[2] / 2]})
    await rec.refused("missing_object", "transform_object", {"name": "Bottle Bdy", "location": [0, 0, 1]})
    await rec.call("make_cap", "duplicate_object",
                   {"name": "Bottle Neck", "new_name": "Bottle Cap", "offset": [0, 0, (NECK[2] + CAP[2]) / 2]})
    await rec.call("shape_cap", "transform_object", {"name": "Bottle Cap", "rotation_deg": [0, 0, 22.5],
                                                     "scale": [CAP[i] / NECK[i] for i in range(3)]})
    await rec.call("apply_cap", "apply_transform", {"name": "Bottle Cap", "location": False, "wait_seconds": 30})
    # 3. organize
    await rec.call("collection_bottle", "create_collection", {"name": "Bottle"})
    await rec.call("collection_studio", "create_collection", {"name": "Studio"})
    await rec.refused("collection_taken", "create_collection", {"name": "Studio"})
    await rec.call("move_parts", "move_to_collection", {"names": PARTS, "collection": "Bottle"})
    await rec.refused("move_with_missing_name", "move_to_collection",
                      {"names": ["Bottle Body", "Nope"], "collection": "Studio"})
    await rec.call("move_backdrop", "move_to_collection", {"names": ["Backdrop"], "collection": "Studio"})
    await rec.call("rename_collection", "rename_collection", {"name": "Bottle", "new_name": "Perfume Bottle"})
    # 4. materials
    for name, values in MATERIALS.items():
        await rec.call(f"material_{name}", "create_material", {"name": name, **values})
    await rec.refused("material_taken", "create_material", {"name": "Glass"})
    await rec.refused("material_bad_hex", "create_material", {"name": "Bad", "base_color": "#GG0000"})
    for obj, mat in ASSIGN.items():
        await rec.call(f"assign_{obj}", "assign_material", {"material": mat, "objects": [obj]})
    await rec.refused("assign_with_missing_name", "assign_material",
                      {"material": "Gold", "objects": ["Bottle Body", "Nope"]})
    await rec.call("tune_gold", "update_material", {"name": "Gold", "roughness": 0.15})
    # 5. camera
    await rec.call("camera", "create_camera", {"name": "Product Camera", "lens_mm": 85, "collection": "Studio"})
    await rec.call("frame", "frame_camera",
                   {"objects": PARTS, "camera": "Product Camera", "view": "hero", "margin": 0.12})
    await rec.refused("frame_missing_camera", "frame_camera", {"objects": PARTS, "camera": "Nope"})
    await rec.refused("frame_a_camera", "frame_camera", {"objects": ["Camera"], "camera": "Product Camera"})
    await rec.refused("frame_bad_view", "frame_camera", {"objects": PARTS, "view": "back"})
    await rec.call("activate_camera", "set_camera", {"name": "Product Camera", "make_scene_camera": True})
    # 6. lighting
    await rec.call("three_point", "create_three_point_lighting",
                   {"objects": PARTS, "camera": "Product Camera", "collection": "Studio"})
    await rec.refused("three_point_again", "create_three_point_lighting", {"objects": PARTS})
    await rec.refused("three_point_zero_intensity", "create_three_point_lighting",
                      {"objects": PARTS, "intensity": 0, "name_prefix": "X "})
    await rec.call("accent", "create_light", {"name": "Accent", "type": "spot", "location": [0.12, -0.18, 0.2],
                                              "target": "Bottle Cap", "power": 2, "spot_size_deg": 25,
                                              "collection": "Studio"})
    await rec.call("dim_accent", "update_light", {"name": "Accent", "power": 1, "color": "#FFE8D0"})
    await rec.refused("accent_sun_setting", "update_light", {"name": "Accent", "angle_deg": 1})
    # 8. protections: a delete nobody confirms changes nothing
    await rec.refused("delete_unconfirmed", "delete_objects", {"names": ["Bottle Cap"], "wait_seconds": 1})
    # 7. finish and inspect
    await rec.call("select", "select_objects", {"names": PARTS, "active": "Bottle Body"})
    await rec.call("inspect", "inspect_scene", {"include_objects": True})
    for part in PARTS:
        await rec.call(f"get_{part}", "get_object", {"name": part})


async def run(params):
    async with Client(params) as client:
        rec = Recorder(client)
        rec.tool_names = sorted(t.name for t in (await client.list_tools()).tools)
        await perfume_workflow(rec)
        return rec


def check_scene(blend, out, engine):
    """(facts, None) or (None, why it could not run)."""
    cmd = [BLENDER, "--background", "--factory-startup", str(blend), "--python", str(HERE / "check_scene.py"), "--",
           str(out), engine, "|".join(PARTS)]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=RENDER_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, f"{engine} render did not finish within {RENDER_TIMEOUT} s"
    line = next((ln for ln in done.stdout.splitlines() if ln.startswith("BSA_SCENE_CHECK ")), None)
    if line is None:
        tail = " | ".join((done.stdout + done.stderr).strip().splitlines()[-6:])
        return None, f"{engine} check exited with code {done.returncode}: {tail}"
    return json.loads(line[len("BSA_SCENE_CHECK "):]), None


class TestPerfumeBottle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        require_blender(cls)
        cls.tmp = temporary_folder("bsa-perfume-")
        cls.out = Path(os.environ.get("BSA_DEMO_OUT") or Path(cls.tmp.name) / "out")
        cls.out.mkdir(parents=True, exist_ok=True)
        cls.blend = cls.out / "perfume_bottle.blend"
        state_file = Path(cls.tmp.name) / "state.json"
        cls.blender = ThrowawayBlender(cls.tmp.name, {
            "BSA_SERVE_SECONDS": "300", "BSA_TEST_PERSON_CONFIRMS": "|".join(PERSON_CONFIRMS),
            "BSA_STATE_FILE": str(state_file), "BSA_SAVE_BLEND": str(cls.blend)})
        try:
            cls.rec = asyncio.run(run(cls.blender.mcp_params(sys.executable)))
        finally:
            cls.exit_code = cls.blender.stop()
        cls.log = "".join(cls.blender.output)
        cls.state = json.loads(state_file.read_text("utf-8"))
        cls.token = Path(cls.blender.env["BSA_TOKEN_FILE"]).read_text().strip()
        (cls.out / "calls.json").write_text(json.dumps(cls.rec.calls, indent=1), "utf-8")
        cls.facts, why = check_scene(cls.blend, cls.out, "CYCLES")
        if cls.facts is None:
            raise AssertionError(f"the saved scene could not be checked: {why}")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def get(self, label):
        return next(c for c in self.rec.calls if c["label"] == label)

    # --- the workflow ---

    def test_all_22_tools_were_used(self):
        self.assertEqual(len(self.rec.tool_names), 22)
        self.assertEqual(sorted(self.rec.called), self.rec.tool_names)

    def test_every_step_succeeded_with_one_undo_step(self):
        for c in (c for c in self.rec.calls if c["expect"] == "ok"):
            with self.subTest(step=c["label"]):
                self.assertFalse(c["is_error"], c["text"])
                data = c["data"]
                if data.get("status") == "executed":
                    data = data["result"]
                if "undo_step" in data:
                    self.assertTrue(data["undo_step"], "no undo step")

    def test_confirmations(self):
        for label in ("delete_defaults", "apply_cap"):
            self.assertEqual(self.get(label)["data"]["status"], "executed", label)
        confirmed = [json.loads(ln.split(" ", 1)[1]) for ln in self.log.splitlines()
                     if ln.startswith("BSA_PERSON_CONFIRMED")]
        self.assertEqual([(c["summary"], c["status"]) for c in confirmed], [(s, "executed") for s in PERSON_CONFIRMS])
        self.assertEqual(self.state["unconfirmed_allowed"], [])
        self.assertNotIn("Cube", self.facts["objects"])
        self.assertNotIn("Light", self.facts["objects"])
        unconfirmed = self.get("delete_unconfirmed")
        self.assertEqual(unconfirmed["data"]["status"], "not_confirmed")
        self.assertTrue(unconfirmed["unchanged"])
        self.assertIn("Bottle Cap", self.facts["objects"])

    def test_refused_calls_change_nothing(self):
        expected = {
            "duplicate_name": "already exists", "rename_to_taken_name": "already exists",
            "negative_size": "above 0", "missing_object": "did you mean ['Bottle Body'",
            "collection_taken": "already exists", "move_with_missing_name": "no object named 'Nope'",
            "material_taken": "already exists", "material_bad_hex": "base_color",
            "assign_with_missing_name": "no object named 'Nope'", "frame_missing_camera": "no object named 'Nope'",
            "frame_a_camera": "not geometry", "frame_bad_view": "view",
            "three_point_again": "'Key Light' already exists", "three_point_zero_intensity": "intensity",
            "accent_sun_setting": "applies to sun lights, not to spot lights",
        }
        refused = [c for c in self.rec.calls if c["expect"] == "refused" and c["label"] != "delete_unconfirmed"]
        self.assertEqual(sorted(c["label"] for c in refused), sorted(expected))
        for c in refused:
            with self.subTest(step=c["label"]):
                self.assertTrue(c["is_error"], c["data"])
                self.assertIn(expected[c["label"]], c["text"])
                self.assertTrue(c["unchanged"], "the scene changed")

    def test_password_never_in_any_result(self):
        self.assertTrue(self.token)
        for c in self.rec.calls:
            self.assertNotIn(self.token, json.dumps(c))

    def test_blender_exited_cleanly(self):
        self.assertEqual(self.exit_code, 0, self.log[-2000:])

    # --- the finished scene, measured in a fresh Blender ---

    def test_objects_and_collections(self):
        objects = self.facts["objects"]
        self.assertEqual(sorted(objects), sorted(PARTS + ["Backdrop", "Camera", "Product Camera", "Key Light",
                                                          "Fill Light", "Rim Light", "Accent"]))
        for part in PARTS:
            self.assertEqual(objects[part]["collections"], ["Perfume Bottle"], part)
        for name in ("Backdrop", "Product Camera", "Key Light", "Fill Light", "Rim Light", "Accent"):
            self.assertEqual(objects[name]["collections"], ["Studio"], name)
        inspect = self.get("inspect")["data"]
        self.assertEqual(inspect["object_count"], 10)
        self.assertEqual(inspect["camera"], "Product Camera")

    def test_dimensions_and_stacking(self):
        objects = self.facts["objects"]
        boxes = {p: objects[p]["box"] for p in PARTS}
        for part, size in zip(PARTS, (BODY, NECK, CAP)):
            lo, hi = boxes[part]
            for axis in range(3):
                self.assertAlmostEqual(hi[axis] - lo[axis], size[axis], places=5, msg=f"{part} axis {axis}")
            self.assertAlmostEqual((lo[0] + hi[0]) / 2, 0, places=5)  # centered on one vertical axis
            self.assertAlmostEqual((lo[1] + hi[1]) / 2, 0, places=5)
        self.assertAlmostEqual(boxes["Bottle Body"][0][2], 0, places=5)  # stands on the backdrop
        self.assertAlmostEqual(boxes["Bottle Neck"][0][2], boxes["Bottle Body"][1][2], places=5)
        self.assertAlmostEqual(boxes["Bottle Cap"][0][2], boxes["Bottle Neck"][1][2], places=5)
        cap = objects["Bottle Cap"]  # scale and rotation were applied (baked) after the person confirmed
        self.assertEqual((cap["scale"], cap["rotation"]), ([1.0, 1.0, 1.0], [0.0, 0.0, 0.0]))
        self.assertTrue(cap["single_user_mesh"])

    def test_materials(self):
        objects, materials = self.facts["objects"], self.facts["materials"]
        for obj, mat in ASSIGN.items():
            self.assertEqual(objects[obj]["materials"], [mat], obj)
        self.assertEqual({k: materials["Glass"][k] for k in ("hex", "roughness", "alpha")},
                         {"hex": "#E8F4F8", "roughness": 0.05, "alpha": 0.25})
        self.assertEqual({k: materials["Gold"][k] for k in ("hex", "metallic", "roughness")},
                         {"hex": "#D4AF37", "metallic": 1.0, "roughness": 0.15})  # updated from 0.2
        self.assertEqual(materials["Cap Black"]["hex"], "#141414")
        self.assertEqual(materials["Studio Grey"]["hex"], "#8A8A8A")

    def test_camera_framing(self):
        self.assertEqual(self.facts["scene_camera"], "Product Camera")
        frame = self.facts["frame"]
        self.assertEqual((frame["camera_type"], frame["lens"]), ("PERSP", 85.0))
        self.assertTrue(frame["in_front"])
        (x0, x1), (y0, y1) = frame["x"], frame["y"]
        self.assertGreaterEqual(min(x0, y0), 0.12 - 0.02)  # inside the frame, margin kept
        self.assertLessEqual(max(x1, y1), 1 - 0.12 + 0.02)
        self.assertGreater(max(x1 - x0, y1 - y0), 0.7)  # the bottle fills the frame
        self.assertEqual(self.get("frame")["data"]["warnings"], [])

    def test_lighting(self):
        lights = self.facts["lights"]
        self.assertEqual(sorted(lights), ["Accent", "Fill Light", "Key Light", "Rim Light"])
        for name in ("Key Light", "Fill Light", "Rim Light"):
            self.assertEqual((lights[name]["type"], lights[name]["visible_camera"]), ("AREA", False), name)
        self.assertEqual((lights["Accent"]["type"], lights["Accent"]["energy"]), ("SPOT", 1.0))
        self.assertEqual(self.get("three_point")["data"]["warnings"], [])  # the factory light was deleted first

    def test_no_leaked_data(self):
        """Newly unused data may only be what the confirmed delete left behind (Blender drops it when saving)."""
        start, end = self.state["unused_at_start"], self.state["unused"]
        new = {k: sorted(set(end[k]) - set(start[k])) for k in end}
        self.assertEqual({k: v for k, v in new.items() if v}, {"meshes": ["Cube"], "lights": ["Light"]})

    # --- renders of the saved scene ---

    def assert_render(self, facts):
        render = facts["render"]
        self.assertEqual(render["non_finite"], 0)
        self.assertGreater(render["std"], 0.02, "the image is flat")
        self.assertGreater(abs(render["bottle_mean"] - render["background_mean"]) + render["bottle_std"], 0.05,
                           "nothing visible where the bottle should be")
        self.assertLess(render["bottle_clipped_share"], 0.3)

    def test_cycles_render(self):
        self.assert_render(self.facts)

    def test_eevee_render(self):
        facts, why = check_scene(self.blend, self.out, "BLENDER_EEVEE")
        if facts is None:
            if EEVEE_REQUIRED:
                self.fail(f"EEVEE is required here (REQUIRE_EEVEE=1) but could not run: {why}")
            print(f"\n::warning title=EEVEE not tested::{why}", flush=True)
            self.skipTest(f"EEVEE unavailable here: {why}")
        self.assert_render(facts)
        self.assertEqual(facts["objects"], self.facts["objects"])  # same scene, whatever the engine


if __name__ == "__main__":
    unittest.main()
