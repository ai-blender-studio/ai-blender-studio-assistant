# SPDX-License-Identifier: GPL-3.0-or-later
"""create / update lights and three-point lighting."""

import math

import bpy
from mathutils import Vector

from test_cameras import StagingTestCase
from test_objects import close, fails, run


def shines_along(name):
    return bpy.data.objects[name].matrix_world.to_quaternion() @ Vector((0, 0, -1))


class TestCreateLight(StagingTestCase):
    def test_each_type_with_its_settings(self):
        r = run("light.create", name="T_point", power=1000, color="#FF8000", size=0.1, location=[0, 0, 3])
        self.assertEqual((r["light"]["type"], r["light"]["power"], r["light"]["color_hex"], r["light"]["size"]),
                         ("point", 1000.0, "#FF8000", 0.1))
        self.assertTrue(close(bpy.data.objects["T_point"].data.color, [1.0, 0.2159, 0.0], tol=1e-3))
        r = run("light.create", name="T_sun", type="sun", angle_deg=2)
        self.assertEqual((r["light"]["power"], r["light"]["power_unit"], r["light"]["angle_deg"]), (1.0, "W/m^2", 2.0))
        r = run("light.create", name="T_spot", type="spot", power=500, spot_size_deg=30, spot_blend=0.4, size=0.05)
        self.assertAlmostEqual(r["light"]["spot_size_deg"], 30.0, places=4)
        self.assertEqual(r["light"]["spot_blend"], 0.4)
        r = run("light.create", name="T_area", type="area", shape="rectangle", size=2, size_y=0.5)
        self.assertEqual((r["light"]["shape"], r["light"]["size"], r["light"]["size_y"], r["light"]["power"]),
                         ("rectangle", 2.0, 0.5, 10.0))  # 10 W: Blender's Add-menu default
        self.assertTrue(r["undo_step"])
        self.assertTrue(r["light"]["created_by_assistant"])

    def test_aim_at_a_target(self):
        run("light.create", name="T_spot", type="spot", location=[2, -3, 4], target="Cube")
        expected = (Vector((0, 0, 0)) - Vector((2, -3, 4))).normalized()
        self.assertTrue(close(shines_along("T_spot"), expected, tol=1e-4))

    def test_settings_for_another_type_are_refused(self):
        cases = [(dict(type="point", spot_size_deg=30), "applies to spot lights, not to point"),
                 (dict(type="spot", shape="disk"), "applies to area lights, not to spot"),
                 (dict(type="sun", size=1), "size does not apply to sun"),
                 (dict(type="area", angle_deg=1), "applies to sun lights, not to area"),
                 (dict(type="area", size_y=1), "rectangle and ellipse"),
                 (dict(type="spot", spot_blend=2), "at most 1"),
                 (dict(type="point", rotation_deg=[0, 0, 0], target="Cube"), "not both"),
                 (dict(type="point", target="T_bad"), "cannot aim at itself"),
                 (dict(type="point", target="Nope"), "no object"),
                 (dict(type="point", color="orange"), "color must be"),
                 (dict(type="point", power=-1), "at least 0"),
                 (dict(type="laser"), "one of")]
        for params, message in cases:
            with self.subTest(params=params):
                self.assertIn(message, fails("light.create", name="T_bad", **params))
        self.assertIn("already exists", fails("light.create", name="Light"))
        self.assertNotIn("T_bad", bpy.data.objects)
        self.assertEqual(set(bpy.data.lights.keys()), self.data_before[1])


class TestUpdateLight(StagingTestCase):
    def setUp(self):
        super().setUp()
        run("light.create", name="T_spot", type="spot", power=500, location=[0, -3, 3])

    def test_update_settings_and_aim(self):
        r = run("light.update", name="T_spot", power=800, color=[1, 1, 1], spot_size_deg=20, target="Cube")
        self.assertEqual((r["light"]["power"], r["light"]["color_hex"]), (800.0, "#FFFFFF"))
        self.assertAlmostEqual(r["light"]["spot_size_deg"], 20.0, places=4)
        self.assertTrue(close(shines_along("T_spot"), (-Vector((0, -3, 3))).normalized(), tol=1e-4))
        self.assertTrue(r["undo_step"])

    def test_refusals_are_all_or_nothing(self):
        self.assertIn("applies to sun lights", fails("light.update", name="T_spot", power=1, angle_deg=1))
        self.assertIn("at least one", fails("light.update", name="T_spot"))
        self.assertIn("not a light; lights in this scene: ['Light', 'T_spot']", fails("light.update", name="Cube",
                                                                                      power=1))
        self.assertIn("did you mean", fails("light.update", name="T_spto", power=1))
        self.assertEqual(bpy.data.objects["T_spot"].data.energy, 500.0)

    def test_shared_data_animation_and_constraints(self):
        run("object.duplicate", name="T_spot", new_name="T_twin", linked=True)
        self.assertIn("shared with ['T_twin']", fails("light.update", name="T_spot", power=1))
        run("light.update", name="T_spot", rotation_deg=[10, 0, 0])  # direction is the object's own: allowed
        self.assertEqual(run("light.update", name="T_spot", power=1, allow_shared=True)["changed_shared"], ["T_twin"])
        bpy.data.objects["T_spot"].data.keyframe_insert("energy", frame=1)
        self.assertIn("animation on its data ['energy']", fails("light.update", name="T_spot", power=2,
                                                                allow_shared=True))
        bpy.data.objects["T_spot"].constraints.new("TRACK_TO")
        self.assertIn("constraints", fails("light.update", name="T_spot", target="Cube"))


class TestThreePoint(StagingTestCase):
    def setUp(self):
        super().setUp()
        run("camera.create", name="T_front", location=[0, -10, 0])  # looks along +Y at the cube

    def lights(self, prefix=""):
        return [bpy.data.objects[f"{prefix}{n} Light"] for n in ("Key", "Fill", "Rim")]

    def test_layout_relative_to_a_front_camera(self):
        r = run("light.three_point", objects=["Cube"], camera="T_front")
        key, fill, rim = self.lights()
        self.assertLess(key.location.x, 0)  # key on the camera's left
        self.assertGreater(fill.location.x, 0)  # fill opposite
        self.assertGreater(rim.location.y, 0)  # rim behind the subject...
        self.assertGreater(rim.location.x, 0)  # ...on the side opposite the key
        self.assertTrue(all(o.location.z > 0 for o in (key, fill, rim)))
        for obj in (key, fill, rim):
            self.assertEqual(obj.data.type, "AREA")
            self.assertFalse(obj.visible_camera)
            self.assertTrue(close(shines_along(obj.name), (-obj.location).normalized(), tol=1e-4))
        def illuminance(obj):  # power / (pi d^2): what reaches the subject
            return obj.data.energy / (math.pi * obj.location.length ** 2)
        self.assertAlmostEqual(illuminance(key) / illuminance(fill), 4.0, places=3)  # key:fill 4:1
        self.assertEqual(rim.data.shape, "RECTANGLE")
        self.assertGreater(rim.data.size_y, rim.data.size)  # a tall strip
        self.assertIn("other lights still light the scene: ['Light']", r["warnings"][0])
        self.assertTrue(r["undo_step"])

    def test_key_right_intensity_and_scale(self):
        run("light.three_point", objects=["Cube"], camera="T_front", key_side="right", intensity=2, name_prefix="R ")
        key, fill, rim = self.lights("R ")
        self.assertGreater(key.location.x, 0)
        self.assertLess(rim.location.x, 0)
        radius = math.sqrt(12) / 2  # the default 2 m cube
        self.assertAlmostEqual(key.data.energy, 2 * 4.0 * math.pi * (4 * radius) ** 2, places=3)

    def test_power_follows_the_inverse_square_law(self):
        run("object.create", objects=[{"type": "cube", "name": "T_small", "dimensions": [0.2, 0.2, 0.2],
                                       "location": [0, 0, 0]}])
        run("light.three_point", objects=["T_small"], camera="T_front", name_prefix="S ")
        run("light.three_point", objects=["Cube"], camera="T_front", name_prefix="B ")
        small, big = bpy.data.objects["S Key Light"].data.energy, bpy.data.objects["B Key Light"].data.energy
        self.assertAlmostEqual(big / small, 100, places=3)  # 10x the size -> 100x the power

    def test_refusals_and_no_camera(self):
        run("light.three_point", objects=["Cube"], camera="T_front")
        self.assertIn("'Key Light' already exists", fails("light.three_point", objects=["Cube"]))
        self.assertIn("not geometry", fails("light.three_point", objects=["Light"], name_prefix="X "))
        self.assertIn("one of", fails("light.three_point", objects=["Cube"], key_side="top", name_prefix="X "))
        self.assertIn("at least 0.01", fails("light.three_point", objects=["Cube"], intensity=0, name_prefix="X "))
        self.assertNotIn("X Key Light", bpy.data.objects)
        bpy.context.scene.camera = None
        r = run("light.three_point", objects=["Cube"], name_prefix="N ")
        self.assertIn("no camera", r["warnings"][0])
        self.assertLess(bpy.data.objects["N Key Light"].location.x, 0)  # front view: key on the left
