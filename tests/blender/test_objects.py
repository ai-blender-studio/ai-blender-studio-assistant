# SPDX-License-Identifier: GPL-3.0-or-later
"""Object commands against Blender's factory startup scene (Cube, Camera, Light). Every test cleans up."""

import math
import unittest
from unittest import mock

import bpy

from blender_studio_assistant.commands import dispatch
from blender_studio_assistant.commands import objects as objcmd


def run(cmd, **params):
    result, error = dispatch(cmd, params)
    if error:
        raise AssertionError(f"{cmd} failed: {error}")
    return result


def fails(cmd, **params):
    """Return the CommandError message (and assert it is one, with no traceback)."""
    result, error = dispatch(cmd, params)
    if error is None:
        raise AssertionError(f"{cmd} should have failed but returned {result}")
    assert error["type"] == "CommandError", error
    assert "traceback" not in error, error
    return error["message"]


def close(a, b, tol=1e-5):
    return all(abs(x - y) <= tol for x, y in zip(a, b)) and len(a) == len(b)


class ObjectTestCase(unittest.TestCase):
    def setUp(self):
        self.before = set(bpy.data.objects.keys())
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for name in set(bpy.data.objects.keys()) - self.before:
            obj = bpy.data.objects[name]
            data = obj.data
            bpy.data.objects.remove(obj)
            if data is not None and data.users == 0:
                bpy.data.meshes.remove(data)


class TestCreate(ObjectTestCase):
    def test_each_primitive_has_exact_dimensions(self):
        specs = [
            {"type": "cube", "name": "T_cube", "dimensions": [0.3, 0.2, 0.1]},
            {"type": "uv_sphere", "name": "T_sphere", "dimensions": [0.4, 0.4, 0.4]},
            {"type": "cylinder", "name": "T_cyl", "dimensions": [0.05, 0.05, 0.15]},
            {"type": "cone", "name": "T_cone", "dimensions": [1.0, 0.5, 2.0]},
            {"type": "plane", "name": "T_plane", "dimensions": [3.0, 1.5, 0]},
        ]
        result = run("object.create", objects=specs)
        self.assertEqual([o["name"] for o in result["created"]], [s["name"] for s in specs])
        for spec in specs:
            obj = bpy.data.objects[spec["name"]]
            with self.subTest(spec["type"]):
                self.assertTrue(close(obj.dimensions, spec["dimensions"]), list(obj.dimensions))
                self.assertEqual(list(obj.scale), [1.0, 1.0, 1.0])
                self.assertTrue(obj["bsa_created"])
                self.assertEqual(len(obj.data.uv_layers), 1)
        self.assertTrue(result["undo_step"])
        self.assertEqual(result["warnings"], [])

    def test_perfume_bottle_example(self):
        """'A cylinder 15 cm tall and 5 cm wide', placed and rotated."""
        r = run("object.create", objects=[{"type": "cylinder", "name": "Bottle", "dimensions": [0.05, 0.05, 0.15],
                                           "location": [0.1, -0.2, 0.075], "rotation_deg": [0, 0, 45]}])
        obj = bpy.data.objects["Bottle"]
        self.assertTrue(close(obj.location, [0.1, -0.2, 0.075]))
        self.assertTrue(close([math.degrees(a) for a in obj.rotation_euler], [0, 0, 45]))
        self.assertTrue(close(r["created"][0]["rotation_deg"], [0, 0, 45]))
        self.assertTrue(close(r["created"][0]["dimensions"], [0.05, 0.05, 0.15]))

    def test_defaults(self):
        r = run("object.create", objects=[{"type": "uv_sphere"}])
        created = r["created"][0]
        self.assertTrue(created["name"].startswith("Sphere"))
        self.assertTrue(close(created["dimensions"], [2, 2, 2]))
        self.assertEqual(created["collections"], ["Collection"])  # the active collection

    def test_segments_and_rings(self):
        run("object.create", objects=[{"type": "cylinder", "name": "T_seg", "segments": 8},
                                      {"type": "uv_sphere", "name": "T_rings", "segments": 12, "rings": 6}])
        self.assertEqual(len(bpy.data.objects["T_seg"].data.vertices), 16)
        self.assertEqual(len(bpy.data.objects["T_rings"].data.vertices), 12 * 5 + 2)

    def test_collection_choice(self):
        r = run("object.create", objects=[{"type": "cube", "name": "T_master", "collection": "Scene Collection"}])
        self.assertEqual(r["created"][0]["collections"], ["Scene Collection"])
        msg = fails("object.create", objects=[{"type": "cube", "name": "T_nocol", "collection": "Nope"}])
        self.assertIn("no collection 'Nope'", msg)

    def test_existing_name_is_refused_and_nothing_is_created(self):
        msg = fails("object.create", objects=[{"type": "cube", "name": "T_ok"}, {"type": "cube", "name": "Cube"}])
        self.assertIn("already exists", msg)
        self.assertNotIn("T_ok", bpy.data.objects)

    def test_duplicate_names_in_one_request(self):
        fails("object.create", objects=[{"type": "cube", "name": "T_dup"}, {"type": "cone", "name": "T_dup"}])
        self.assertNotIn("T_dup", bpy.data.objects)

    def test_rollback_when_creation_fails_midway(self):
        real = objcmd._create_one
        calls = []

        def flaky(spec):
            calls.append(spec["name"])
            if len(calls) == 2:
                raise RuntimeError("simulated failure")
            return real(spec)

        meshes_before = set(bpy.data.meshes.keys())
        with mock.patch.object(objcmd, "_create_one", flaky):
            result, error = dispatch("object.create", {"objects": [{"type": "cube", "name": "T_r1"},
                                                                   {"type": "cube", "name": "T_r2"}]})
        self.assertIsNone(result)
        self.assertEqual(error["type"], "RuntimeError")
        self.assertNotIn("T_r1", bpy.data.objects)
        self.assertEqual(set(bpy.data.meshes.keys()), meshes_before)

    def test_invalid_specs(self):
        bad = [
            ([], "non-empty list"),
            ("cube", "non-empty list"),
            ([{"type": "torus"}], "must be one of"),
            ([{"type": "cube", "dimensions": [1, 1]}], "3 finite numbers"),
            ([{"type": "cube", "dimensions": [1, 0, 1]}], "above 0"),
            ([{"type": "cube", "dimensions": [1, -1, 1]}], "above 0"),
            ([{"type": "cube", "dimensions": [1, float("nan"), 1]}], "finite"),
            ([{"type": "cube", "dimensions": [1, True, 1]}], "finite numbers"),
            ([{"type": "plane", "dimensions": [1, 1, 1]}], "plane needs"),
            ([{"type": "cube", "segments": 8}], "only applies"),
            ([{"type": "cylinder", "rings": 8}], "only applies"),
            ([{"type": "cylinder", "segments": 2}], "at least 3"),
            ([{"type": "cylinder", "segments": 8.5}], "whole number"),
            ([{"type": "cube", "name": ""}], "non-empty string"),
            ([{"type": "cube", "name": "a\nb"}], "control characters"),
            ([{"type": "cube", "color": "red"}], "unknown field"),
            ([{"type": "cube"}] * 51, "at most 50"),
            (["cube"], "must be an object"),
        ]
        count = len(bpy.data.objects)
        for objects, expected in bad:
            with self.subTest(objects=str(objects)[:60]):
                self.assertIn(expected, fails("object.create", objects=objects))
        self.assertEqual(len(bpy.data.objects), count)

    def test_unit_scale_warning(self):
        units = bpy.context.scene.unit_settings
        self.addCleanup(setattr, units, "scale_length", units.scale_length)
        units.scale_length = 0.001
        r = run("object.create", objects=[{"type": "cube", "name": "T_mm"}])
        self.assertIn("unit scale is 0.001", r["warnings"][0])


class TestTransform(ObjectTestCase):
    def setUp(self):
        super().setUp()
        run("object.create", objects=[{"type": "cube", "name": "T_move", "dimensions": [1, 1, 1]}])

    def test_absolute(self):
        r = run("object.transform", name="T_move", location=[1, 2, 3], rotation_deg=[0, 0, 90], scale=[1, 2, 3])
        obj = bpy.data.objects["T_move"]
        self.assertTrue(close(obj.location, [1, 2, 3]))
        self.assertTrue(close(r["object"]["rotation_deg"], [0, 0, 90]))
        self.assertTrue(close(obj.scale, [1, 2, 3]))
        self.assertTrue(r["undo_step"])

    def test_relative_move_20cm_right(self):
        run("object.transform", name="T_move", location=[0.5, 0, 0])
        run("object.transform", name="T_move", location=[0.2, 0, 0], mode="relative")
        self.assertTrue(close(bpy.data.objects["T_move"].location, [0.7, 0, 0]))

    def test_relative_rotation_and_scale(self):
        run("object.transform", name="T_move", rotation_deg=[0, 0, 30], scale=2)
        run("object.transform", name="T_move", rotation_deg=[0, 0, 15], scale=[1, 0.5, 1], mode="relative")
        obj = bpy.data.objects["T_move"]
        self.assertTrue(close([math.degrees(a) for a in obj.rotation_euler], [0, 0, 45]))
        self.assertTrue(close(obj.scale, [2, 1, 2]))

    def test_quaternion_objects(self):
        obj = bpy.data.objects["T_move"]
        obj.rotation_mode = "QUATERNION"
        r = run("object.transform", name="T_move", rotation_deg=[90, 0, 0])
        self.assertTrue(close(r["object"]["rotation_deg"], [90, 0, 0]))
        self.assertEqual(obj.rotation_mode, "QUATERNION")  # mode is kept
        r = run("object.transform", name="T_move", rotation_deg=[0, 0, 0])
        self.assertTrue(close(r["object"]["rotation_deg"], [0, 0, 0]))

    def test_axis_angle_objects(self):
        bpy.data.objects["T_move"].rotation_mode = "AXIS_ANGLE"
        r = run("object.transform", name="T_move", rotation_deg=[0, 0, 60])
        self.assertTrue(close(r["object"]["rotation_deg"], [0, 0, 60]))

    def test_invalid(self):
        self.assertIn("at least one", fails("object.transform", name="T_move"))
        self.assertIn("must not be 0", fails("object.transform", name="T_move", scale=0))
        self.assertIn("must not be 0", fails("object.transform", name="T_move", scale=[1, 0, 1]))
        self.assertIn("one of", fails("object.transform", name="T_move", location=[0, 0, 0], mode="add"))
        self.assertIn("3 finite", fails("object.transform", name="T_move", location=[0, 0]))
        self.assertIn("no object named 'T_mvoe'", fails("object.transform", name="T_mvoe", location=[0, 0, 0]))
        self.assertIn("did you mean", fails("object.transform", name="T_mvoe", location=[0, 0, 0]))
        self.assertTrue(close(bpy.data.objects["T_move"].location, [0, 0, 0]))  # failed calls changed nothing

    def test_works_on_camera_and_light(self):
        cam = bpy.data.objects["Camera"]
        old = cam.location.copy()
        self.addCleanup(setattr, cam, "location", old)
        run("object.transform", name="Camera", location=[0, 0, 1], mode="relative")
        self.assertTrue(close(cam.location, old + type(old)((0, 0, 1))))


class TestGetAndSelect(ObjectTestCase):
    def test_get_mesh_camera_light(self):
        run("object.create", objects=[{"type": "cube", "name": "T_get", "dimensions": [1, 2, 3],
                                       "location": [10, 0, 0]}])
        info = run("object.get", name="T_get")
        self.assertEqual(info["mesh"]["vertices"], 8)
        self.assertTrue(info["created_by_assistant"])
        self.assertTrue(close(info["world_bounds"]["min"], [9.5, -1, -1.5]))
        self.assertTrue(close(info["world_bounds"]["max"], [10.5, 1, 1.5]))
        cam = run("object.get", name="Camera")["camera"]
        self.assertTrue(cam["is_scene_camera"])
        self.assertGreater(cam["lens_mm"], 0)
        light = run("object.get", name="Light")["light"]
        self.assertEqual(light["type"], "POINT")
        self.assertFalse(run("object.get", name="Cube")["created_by_assistant"])
        self.assertIn("no object", fails("object.get", name="Missing"))

    def test_select_replace_add_active(self):
        vl = bpy.context.view_layer
        before = [o.name for o in vl.objects if o.select_get()], vl.objects.active
        self.addCleanup(self._restore_selection, before)
        r = run("object.select", names=["Cube", "Light"], active="Light")
        self.assertEqual(r["selected"], ["Cube", "Light"])
        self.assertEqual(r["active"], "Light")
        r = run("object.select", names=["Camera"], mode="add")
        self.assertEqual(r["selected"], ["Camera", "Cube", "Light"])
        r = run("object.select", names=[])
        self.assertEqual(r["selected"], [])
        self.assertTrue(r["undo_step"])

    def test_select_is_all_or_nothing(self):
        run("object.select", names=["Cube"])
        self.assertIn("no object", fails("object.select", names=["Camera", "Nope"]))
        self.assertEqual([o.name for o in bpy.context.view_layer.objects if o.select_get()], ["Cube"])
        self.assertIn("active must be one of", fails("object.select", names=["Cube"], active="Light"))
        self.assertIn("names must be a list", fails("object.select", names="Cube"))

    @staticmethod
    def _restore_selection(before):
        names, active = before
        vl = bpy.context.view_layer
        for o in vl.objects:
            o.select_set(o.name in names)
        vl.objects.active = active
