# SPDX-License-Identifier: GPL-3.0-or-later
"""create / set / frame cameras."""

import math

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

from test_objects import ObjectTestCase, close, fails, run


class StagingTestCase(ObjectTestCase):
    """Removes cameras and lights a test made (with their data) and restores the scene camera."""

    def setUp(self):
        super().setUp()
        scene = bpy.context.scene
        self.addCleanup(setattr, scene, "camera", scene.camera)
        self.data_before = (set(bpy.data.cameras.keys()), set(bpy.data.lights.keys()))
        self.addCleanup(self._remove_new_staging)  # runs before ObjectTestCase's cleanup

    def _remove_new_staging(self):
        for name in set(bpy.data.objects.keys()) - self.before:
            obj = bpy.data.objects[name]
            if obj.type in ("CAMERA", "LIGHT"):
                bpy.data.objects.remove(obj)
        for collection, before in ((bpy.data.cameras, self.data_before[0]), (bpy.data.lights, self.data_before[1])):
            for name in set(collection.keys()) - before:
                collection.remove(collection[name])

    def corners(self, name):
        obj = bpy.data.objects[name]
        return [obj.matrix_world @ Vector(c) for c in obj.bound_box]


class TestCreateAndSet(StagingTestCase):
    def test_create_perspective_defaults_keep_the_scene_camera(self):
        r = run("camera.create", name="T_cam")
        c = r["camera"]
        self.assertEqual((c["type"], c["lens_mm"], c["is_scene_camera"]), ("perspective", 50.0, False))
        self.assertTrue(close(c["rotation_deg"], [90, 0, 0], tol=1e-4))
        self.assertEqual(bpy.context.scene.camera.name, "Camera")
        self.assertTrue(c["created_by_assistant"])
        self.assertTrue(r["undo_step"])
        self.assertNotIn("previous_scene_camera", r)

    def test_create_orthographic_and_make_scene_camera(self):
        r = run("camera.create", name="T_ortho", type="orthographic", ortho_scale=3, location=[0, -5, 1],
                make_scene_camera=True)
        self.assertEqual((r["camera"]["type"], r["camera"]["ortho_scale"]), ("orthographic", 3.0))
        self.assertEqual(r["previous_scene_camera"], "Camera")
        self.assertEqual(bpy.context.scene.camera.name, "T_ortho")

    def test_first_camera_becomes_the_scene_camera(self):
        bpy.context.scene.camera = None
        self.assertTrue(run("camera.create", name="T_first")["camera"]["is_scene_camera"])

    def test_create_refusals_change_nothing(self):
        before = set(bpy.data.objects.keys())
        self.assertIn("already exists", fails("camera.create", name="Camera"))
        self.assertIn("one of", fails("camera.create", name="T_x", type="fisheye"))
        self.assertIn("orthographic", fails("camera.create", name="T_x", type="orthographic", lens_mm=50))
        self.assertIn("perspective", fails("camera.create", name="T_x", ortho_scale=2))
        self.assertIn("at least 1", fails("camera.create", name="T_x", lens_mm=0.5))
        self.assertIn("above 0", fails("camera.create", name="T_x", type="orthographic", ortho_scale=0))
        self.assertIn("no collection", fails("camera.create", name="T_x", collection="Nope"))
        self.assertIn("shorter name", fails("camera.create", name="C" * 300))
        self.assertEqual(set(bpy.data.objects.keys()), before)
        self.assertEqual(set(bpy.data.cameras.keys()), self.data_before[0])

    def test_set_camera(self):
        run("camera.create", name="T_cam")
        r = run("camera.set", name="T_cam", lens_mm=85, clip_end=500, make_scene_camera=True)
        self.assertEqual((r["camera"]["lens_mm"], r["camera"]["clip_end"]), (85.0, 500.0))
        self.assertEqual(r["previous_scene_camera"], "Camera")
        r = run("camera.set", type="orthographic", ortho_scale=2.5)  # the scene camera is now T_cam
        self.assertEqual((r["camera"]["name"], r["camera"]["ortho_scale"]), ("T_cam", 2.5))
        self.assertTrue(r["undo_step"])

    def test_set_refusals(self):
        run("camera.create", name="T_cam")
        self.assertIn("not a camera; cameras in this scene: ['Camera', 'T_cam']", fails("camera.set", name="Cube",
                                                                                      lens_mm=85))
        self.assertIn("did you mean", fails("camera.set", name="T_cma", lens_mm=85))
        self.assertIn("at least one", fails("camera.set", name="T_cam"))
        self.assertIn("below clip_end", fails("camera.set", name="T_cam", clip_start=10, clip_end=5))
        self.assertIn("orthographic", fails("camera.set", name="T_cam", ortho_scale=3))
        self.assertEqual(bpy.data.objects["T_cam"].data.lens, 50.0)

    def test_shared_camera_data_and_animation(self):
        run("camera.create", name="T_cam")
        run("object.duplicate", name="T_cam", new_name="T_twin", linked=True)
        self.assertIn("shared with ['T_twin']", fails("camera.set", name="T_cam", lens_mm=85))
        self.assertEqual(run("camera.set", name="T_cam", lens_mm=85, allow_shared=True)["changed_shared"], ["T_twin"])
        bpy.data.objects["T_cam"].data.keyframe_insert("lens", frame=1)
        self.assertIn("animation on its data ['lens']", fails("camera.set", name="T_cam", lens_mm=35,
                                                              allow_shared=True))
        self.assertEqual(bpy.data.objects["T_cam"].data.lens, 85.0)


class TestFrame(StagingTestCase):
    def setUp(self):
        super().setUp()
        run("object.create", objects=[{"type": "cylinder", "name": "T_bottle", "dimensions": [0.07, 0.07, 0.2],
                                       "location": [1, 2, 0.1]}])
        run("camera.create", name="T_cam")

    def projected(self, margin):
        scene, cam = bpy.context.scene, bpy.data.objects["T_cam"]
        points = [world_to_camera_view(scene, cam, c) for c in self.corners("T_bottle")]
        self.assertTrue(all(p.z > 0 for p in points), "object behind the camera")
        lo = min(min(p.x, p.y) for p in points)
        hi = max(max(p.x, p.y) for p in points)
        self.assertGreaterEqual(lo, margin - 0.02)
        self.assertLessEqual(hi, 1 - margin + 0.02)
        span = max(max(p.x for p in points) - min(p.x for p in points), max(p.y for p in points) - min(p.y for p in points))
        self.assertGreater(span, (1 - 2 * margin) * 0.85)  # it fills the frame, not a dot in the middle
        return points

    def test_every_view_fits_for_both_camera_types(self):
        center = Vector((1, 2, 0.1))
        # (azimuth, elevation) the camera must look from; it looks exactly that way, while Blender's fit may
        # shift it sideways a little so the whole box fits (perspective)
        expect = {"front": (0, 0), "side": (90, 0), "top": (0, 90), "three_quarter": (45, 25), "hero": (35, 8)}
        for kind in ("perspective", "orthographic"):
            run("camera.set", name="T_cam", type=kind)
            for view, (azimuth, elevation) in expect.items():
                with self.subTest(type=kind, view=view):
                    r = run("camera.frame", objects=["T_bottle"], camera="T_cam", view=view, margin=0.1)
                    self.assertTrue(r["undo_step"])
                    self.assertEqual(r["warnings"], [])
                    cam = bpy.data.objects["T_cam"]
                    az, el = math.radians(azimuth), math.radians(elevation)
                    toward = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
                    forward = cam.matrix_world.to_quaternion() @ Vector((0, 0, -1))
                    self.assertTrue(close(forward, -toward, tol=1e-4), f"looks along {forward}")
                    offset = cam.matrix_world.translation - center
                    self.assertGreater(offset.normalized().dot(toward), 0.98, "camera is not on the view's side")
                    self.projected(0.1)

    def test_lens_in_the_same_step_and_scene_camera_default(self):
        run("camera.set", name="T_cam", make_scene_camera=True)
        r = run("camera.frame", objects=["T_bottle"], view="hero", lens_mm=85, margin=0.2)
        self.assertEqual((r["camera"]["name"], r["camera"]["lens_mm"]), ("T_cam", 85.0))
        self.projected(0.2)

    def test_refusals_change_nothing(self):
        cam = bpy.data.objects["T_cam"]
        before = cam.matrix_world.copy()
        self.assertIn("one of", fails("camera.frame", objects=["T_bottle"], camera="T_cam", view="back"))
        self.assertIn("at most 0.45", fails("camera.frame", objects=["T_bottle"], camera="T_cam", margin=0.5))
        self.assertIn("not geometry", fails("camera.frame", objects=["Light"], camera="T_cam"))
        self.assertIn("not geometry", fails("camera.frame", objects=["T_cam"], camera="T_cam"))
        self.assertIn("not a camera", fails("camera.frame", objects=["T_bottle"], camera="Cube"))
        self.assertIn("no object named 'Nope'", fails("camera.frame", objects=["T_bottle"], camera="Nope"))
        self.assertIn("non-empty list", fails("camera.frame", objects=[], camera="T_cam"))
        empty = bpy.data.objects.new("T_empty_mesh", bpy.data.meshes.new("T_empty_mesh"))
        bpy.context.scene.collection.objects.link(empty)
        self.assertIn("no size", fails("camera.frame", objects=["T_empty_mesh"], camera="T_cam"))
        constraint = cam.constraints.new("TRACK_TO")
        self.assertIn("constraints ['Track To']", fails("camera.frame", objects=["T_bottle"], camera="T_cam"))
        cam.constraints.remove(constraint)
        cam.keyframe_insert("location", frame=1)
        self.assertIn("animation on ['location']", fails("camera.frame", objects=["T_bottle"], camera="T_cam"))
        self.assertEqual(cam.matrix_world, before)

    def test_animated_parent_is_refused(self):
        turntable = bpy.data.objects.new("T_turntable", None)
        bpy.context.scene.collection.objects.link(turntable)
        turntable.keyframe_insert("rotation_euler", frame=1)
        bpy.data.objects["T_cam"].parent = turntable
        self.assertIn("parent 'T_turntable' with animation on ['rotation_euler']",
                      fails("camera.frame", objects=["T_bottle"], camera="T_cam"))

    def test_action_without_a_slot_is_not_animation(self):
        cam = bpy.data.objects["T_cam"]
        cam.animation_data_create().action = bpy.data.actions.new("T_action")
        self.addCleanup(lambda: bpy.data.actions.remove(bpy.data.actions["T_action"]))
        self.assertIsNone(cam.animation_data.action_slot)
        self.assertTrue(run("camera.frame", objects=["T_bottle"], camera="T_cam")["undo_step"])

    def test_timeline_markers_that_switch_cameras(self):
        markers = bpy.context.scene.timeline_markers
        marker = markers.new("T_marker", frame=1)
        self.addCleanup(markers.remove, marker)
        marker.camera = bpy.data.objects["Camera"]
        self.assertIn("timeline markers switch the scene camera (['Camera'])",
                      fails("camera.set", name="T_cam", make_scene_camera=True))
        self.assertIn("timeline markers", fails("camera.create", name="T_other", make_scene_camera=True))
        self.assertNotIn("T_other", bpy.data.objects)
        self.assertEqual(bpy.context.scene.camera.name, "Camera")
        run("camera.set", name="T_cam", lens_mm=35)  # other settings are fine

    def test_no_scene_camera(self):
        bpy.context.scene.camera = None
        self.assertIn("the scene has no camera", fails("camera.frame", objects=["T_bottle"]))

    def test_clipping_warning(self):
        run("camera.set", name="T_cam", clip_start=0.01, clip_end=0.05)
        r = run("camera.frame", objects=["T_bottle"], camera="T_cam")
        self.assertIn("outside the camera's clipping range", r["warnings"][0])
