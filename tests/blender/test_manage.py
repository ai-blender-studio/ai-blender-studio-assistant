# SPDX-License-Identifier: GPL-3.0-or-later
"""rename / duplicate / delete objects and collections."""

import bpy

from blender_studio_assistant import pending
from test_guard import fake_legacy_addon, require_temporary_user_folder
from test_objects import ObjectTestCase, close, fails, run


class CollectionCleanup(ObjectTestCase):
    def setUp(self):
        super().setUp()
        self.collections_before = set(bpy.data.collections.keys())
        pending.clear()
        self.addCleanup(pending.clear)
        self.addCleanup(self._remove_new_collections)

    def _remove_new_collections(self):
        for name in set(bpy.data.collections.keys()) - self.collections_before:
            bpy.data.collections.remove(bpy.data.collections[name])


class TestRename(CollectionCleanup):
    def test_rename(self):
        run("object.create", objects=[{"type": "cube", "name": "T_old"}])
        r = run("object.rename", name="T_old", new_name="T_new")
        self.assertEqual((r["previous_name"], r["object"]["name"]), ("T_old", "T_new"))
        self.assertTrue(r["undo_step"])
        self.assertIn("T_new", bpy.data.objects)
        self.assertNotIn("T_old", bpy.data.objects)

    def test_refusals(self):
        run("object.create", objects=[{"type": "cube", "name": "T_a"}])
        self.assertIn("already exists", fails("object.rename", name="T_a", new_name="Cube"))
        self.assertIn("non-empty string", fails("object.rename", name="T_a", new_name=""))
        self.assertIn("control characters", fails("object.rename", name="T_a", new_name="x\ty"))
        self.assertIn("no object", fails("object.rename", name="Nope", new_name="T_b"))
        self.assertIn("T_a", bpy.data.objects)

    def test_same_name_is_a_no_op(self):
        run("object.create", objects=[{"type": "cube", "name": "T_same"}])
        r = run("object.rename", name="T_same", new_name="T_same")
        self.assertFalse(r["undo_step"])


class TestDuplicate(CollectionCleanup):
    def setUp(self):
        super().setUp()
        run("object.create", objects=[{"type": "cylinder", "name": "T_src", "dimensions": [0.05, 0.05, 0.15],
                                       "location": [1, 0, 0]}])

    def test_independent_copy(self):
        r = run("object.duplicate", name="T_src", new_name="T_copy", offset=[0.3, 0, 0])
        src, copy = bpy.data.objects["T_src"], bpy.data.objects["T_copy"]
        self.assertIsNot(copy.data, src.data)
        self.assertTrue(close(copy.location, [1.3, 0, 0]))
        self.assertTrue(close(copy.dimensions, [0.05, 0.05, 0.15]))
        self.assertEqual(r["object"]["collections"], ["Collection"])  # same collection as the source
        self.assertTrue(copy["bsa_created"])
        self.assertTrue(r["undo_step"])

    def test_linked_copy_shares_data(self):
        run("object.duplicate", name="T_src", new_name="T_link", linked=True)
        self.assertIs(bpy.data.objects["T_link"].data, bpy.data.objects["T_src"].data)

    def test_auto_name_and_target_collection(self):
        run("collection.create", name="T_Products")
        r = run("object.duplicate", name="T_src", collection="T_Products")
        self.assertTrue(r["object"]["name"].startswith("T_src."))
        self.assertEqual(r["object"]["collections"], ["T_Products"])

    def test_camera_and_light_get_their_own_data(self):
        r = run("object.duplicate", name="Light", new_name="T_light2")
        self.assertIsNot(bpy.data.objects["T_light2"].data, bpy.data.objects["Light"].data)
        self.assertEqual(r["object"]["type"], "LIGHT")
        bpy.data.lights.remove(bpy.data.objects["T_light2"].data)

    def test_refusals(self):
        count = len(bpy.data.objects)
        self.assertIn("already exists", fails("object.duplicate", name="T_src", new_name="Cube"))
        self.assertIn("3 finite", fails("object.duplicate", name="T_src", offset=[1, 2]))
        self.assertIn("no collection", fails("object.duplicate", name="T_src", collection="Nope"))
        self.assertIn("true or false", fails("object.duplicate", name="T_src", linked="no"))
        self.assertEqual(len(bpy.data.objects), count)


class TestDelete(CollectionCleanup):
    def setUp(self):
        super().setUp()
        run("object.create", objects=[{"type": "cube", "name": "T_d1"}, {"type": "cone", "name": "T_d2"}])

    def test_request_then_confirm_deletes_all(self):
        r = run("object.delete", names=["T_d1", "T_d2"])
        self.assertEqual(r["status"], "awaiting_confirmation")
        self.assertEqual(r["preview"]["count"], 2)
        self.assertEqual(r["preview"]["not_created_by_assistant"], [])
        self.assertIn("T_d1", bpy.data.objects)  # nothing happens before the confirmation
        req = pending.confirm(r["request_id"])
        self.assertEqual(req.status, "executed", req.error)
        self.assertNotIn("T_d1", bpy.data.objects)
        self.assertNotIn("T_d2", bpy.data.objects)
        self.assertTrue(req.result["undo_step"])

    def test_preview_flags_user_objects_and_scene_camera(self):
        r = run("object.delete", names=["Camera", "T_d1"])
        self.assertEqual(r["preview"]["not_created_by_assistant"], ["Camera"])
        self.assertEqual(r["preview"]["scene_camera"], "Camera")
        pending.cancel(r["request_id"])
        self.assertIn("Camera", bpy.data.objects)

    def test_all_or_nothing_when_one_disappears_before_confirm(self):
        rid = run("object.delete", names=["T_d1", "T_d2"])["request_id"]
        bpy.data.objects.remove(bpy.data.objects["T_d2"])  # changed while waiting
        req = pending.confirm(rid)
        self.assertEqual(req.status, "failed")
        self.assertIn("no object named 'T_d2'", req.error)
        self.assertIn("T_d1", bpy.data.objects)

    def test_refusals(self):
        self.assertIn("non-empty list", fails("object.delete", names=[]))
        self.assertIn("duplicates", fails("object.delete", names=["T_d1", "T_d1"]))
        self.assertIn("no object", fails("object.delete", names=["T_d1", "Nope"]))
        self.assertIn("at most 100", fails("object.delete", names=[f"x{i}" for i in range(101)]))
        bpy.data.objects["T_d2"].parent = bpy.data.objects["T_d1"]
        self.assertIn("has children ['T_d2']", fails("object.delete", names=["T_d1"]))
        run("object.delete", names=["T_d1", "T_d2"])  # parent and child together are fine
        other = bpy.data.scenes.new("T_other_scene")
        self.addCleanup(bpy.data.scenes.remove, other)
        other.collection.objects.link(bpy.data.objects["Cube"])
        self.assertIn("also used in scene(s)", fails("object.delete", names=["Cube"]))
        self.assertEqual(len(pending.waiting()), 1)


class TestCollections(CollectionCleanup):
    def test_create_nested_and_rename(self):
        r = run("collection.create", name="T_Product")
        self.assertEqual(r["parent"], "Scene Collection")
        self.assertTrue(r["undo_step"])
        run("collection.create", name="T_Bottles", parent="T_Product")
        self.assertIn("T_Bottles", [c.name for c in bpy.data.collections["T_Product"].children])
        r = run("collection.rename", name="T_Product", new_name="T_Products")
        self.assertEqual(r["previous_name"], "T_Product")
        self.assertIn("T_Products", bpy.data.collections)

    def test_collection_refusals(self):
        self.assertIn("already exists", fails("collection.create", name="Collection"))
        self.assertIn("already exists", fails("collection.create", name="Scene Collection"))
        self.assertIn("no collection", fails("collection.create", name="T_x", parent="Nope"))
        self.assertIn("cannot be renamed", fails("collection.rename", name="Scene Collection", new_name="T_y"))
        run("collection.create", name="T_c1")
        self.assertIn("already exists", fails("collection.rename", name="T_c1", new_name="Collection"))

    def test_move_and_link(self):
        run("object.create", objects=[{"type": "cube", "name": "T_m1"}, {"type": "cube", "name": "T_m2"}])
        run("collection.create", name="T_Product")
        r = run("collection.move_objects", names=["T_m1", "T_m2"], collection="T_Product")
        self.assertEqual([o["collections"] for o in r["objects"]], [["T_Product"], ["T_Product"]])
        self.assertTrue(r["undo_step"])
        run("collection.create", name="T_Extra")
        run("collection.move_objects", names=["T_m1"], collection="T_Extra", mode="link")
        self.assertEqual(sorted(c.name for c in bpy.data.objects["T_m1"].users_collection), ["T_Extra", "T_Product"])

    def test_move_is_all_or_nothing(self):
        run("object.create", objects=[{"type": "cube", "name": "T_m3"}])
        run("collection.create", name="T_Product")
        self.assertIn("no object", fails("collection.move_objects", names=["T_m3", "Nope"], collection="T_Product"))
        self.assertEqual([c.name for c in bpy.data.objects["T_m3"].users_collection], ["Collection"])
        self.assertIn("one of", fails("collection.move_objects", names=["T_m3"], collection="T_Product", mode="copy"))

    def test_move_out_of_a_collection_shared_with_another_scene_is_refused(self):
        run("object.create", objects=[{"type": "cube", "name": "T_m5"}])
        shared = bpy.data.collections.new("T_shared")
        bpy.context.scene.collection.children.link(shared)
        other = bpy.data.scenes.new("T_other2")
        self.addCleanup(bpy.data.scenes.remove, other)
        other.collection.children.link(shared)
        run("collection.move_objects", names=["T_m5"], collection="T_shared")  # into it: fine
        run("collection.create", name="T_Product")
        msg = fails("collection.move_objects", names=["T_m5"], collection="T_Product")
        self.assertIn("which scene(s) ['T_other2'] also use", msg)
        self.assertEqual([c.name for c in bpy.data.objects["T_m5"].users_collection], ["T_shared"])
        run("collection.move_objects", names=["T_m5"], collection="T_Product", mode="link")  # link is fine

    def test_move_leaves_other_scenes_alone(self):
        run("object.create", objects=[{"type": "cube", "name": "T_m4"}])
        other = bpy.data.scenes.new("T_other")
        self.addCleanup(bpy.data.scenes.remove, other)
        other.collection.objects.link(bpy.data.objects["T_m4"])
        run("collection.create", name="T_Product")
        run("collection.move_objects", names=["T_m4"], collection="T_Product")
        self.assertIn("T_m4", other.collection.objects)


class TestDeleteGuard(CollectionCleanup):
    def test_delete_refused_while_a_code_running_addon_is_enabled(self):
        require_temporary_user_folder(self)
        run("object.create", objects=[{"type": "cube", "name": "T_guarded"}])
        fake_legacy_addon(self)
        self.assertIn("refused: add-ons that run arbitrary Python", fails("object.delete", names=["T_guarded"]))
        self.assertIn("T_guarded", bpy.data.objects)
        self.assertEqual(pending.waiting(), [])
