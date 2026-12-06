# SPDX-License-Identifier: GPL-3.0-or-later
"""create / update / assign materials."""

import bpy

from test_objects import ObjectTestCase, close, fails, run


def face_indices(name):
    mesh = bpy.data.objects[name].data
    values = [0] * len(mesh.polygons)
    mesh.polygons.foreach_get("material_index", values)
    return values


def slot_names(name):
    return [s.material.name if s.material else None for s in bpy.data.objects[name].material_slots]


class MaterialTestCase(ObjectTestCase):
    def setUp(self):
        super().setUp()
        self.materials_before = set(bpy.data.materials.keys())
        self.addCleanup(self._remove_new_materials)  # runs before the object cleanup

    def _remove_new_materials(self):
        for name in set(bpy.data.materials.keys()) - self.materials_before:
            bpy.data.materials.remove(bpy.data.materials[name])

    def two_material_cube(self, name, indices=(0, 1, 0, 1, 0, 1)):
        """A cube with slots [T_A, T_B] and its six faces split between them."""
        run("object.create", objects=[{"type": "cube", "name": name}])
        mesh = bpy.data.objects[name].data
        for mat_name in ("T_A", "T_B"):
            mesh.materials.append(bpy.data.materials.get(mat_name) or bpy.data.materials.new(mat_name))
        mesh.polygons.foreach_set("material_index", list(indices))
        mesh.update()


class TestCreate(MaterialTestCase):
    def test_defaults(self):
        r = run("material.create", name="T_mat")
        m = r["material"]
        self.assertEqual((m["name"], m["base_color_hex"], m["metallic"], m["roughness"], m["alpha"]),
                         ("T_mat", "#E7E7E7", 0.0, 0.5, 1.0))  # Blender's default 0.8 linear grey
        self.assertEqual(m["objects"], [])
        self.assertTrue(m["created_by_assistant"])
        self.assertIn("not used by any object yet", r["note"])
        self.assertTrue(r["undo_step"])

    def test_hex_is_srgb_and_stored_linear(self):
        r = run("material.create", name="T_orange", base_color="#FF8000", metallic=1, roughness=0.2, alpha=0.5)
        node = bpy.data.materials["T_orange"].node_tree.nodes["Principled BSDF"]
        self.assertTrue(close(node.inputs["Base Color"].default_value, [1.0, 0.2159, 0.0, 1.0], tol=1e-3))
        self.assertEqual((node.inputs["Metallic"].default_value, node.inputs["Alpha"].default_value), (1.0, 0.5))
        self.assertAlmostEqual(node.inputs["Roughness"].default_value, 0.2, places=6)
        mat = bpy.data.materials["T_orange"]  # viewport display follows
        self.assertTrue(close(mat.diffuse_color, [1.0, 0.2159, 0.0, 0.5], tol=1e-3))
        self.assertEqual((mat.metallic, round(mat.roughness, 6)), (1.0, 0.2))
        self.assertEqual(r["material"]["base_color_hex"], "#FF8000")
        self.assertNotIn("base_color_hex_approximate", r["material"])

    def test_rgb_list_is_srgb_too(self):
        r = run("material.create", name="T_red", base_color=[1, 0, 0])
        self.assertEqual(r["material"]["base_color_hex"], "#FF0000")
        self.assertEqual(r["material"]["base_color_linear"], [1.0, 0.0, 0.0])
        r = run("material.create", name="T_grey", base_color="808080")  # '#' is optional
        self.assertEqual(r["material"]["base_color_hex"], "#808080")

    def test_refusals_create_nothing(self):
        before = set(bpy.data.materials.keys())
        self.assertIn("already exists", fails("material.create", name="Material"))  # the factory cube's
        for bad in ("#GG0000", "red", "#FFF", [1, 2, 0], [1, 0], [1, 0, True], "#FF000080"):
            with self.subTest(base_color=bad):
                self.assertIn("base_color", fails("material.create", name="T_bad", base_color=bad))
        self.assertIn("at most 1", fails("material.create", name="T_bad", roughness=1.5))
        self.assertIn("at least 0", fails("material.create", name="T_bad", alpha=-0.1))
        self.assertIn("finite number", fails("material.create", name="T_bad", metallic=True))
        self.assertIn("finite number", fails("material.create", name="T_bad", metallic=float("nan")))
        self.assertIn("shorter name", fails("material.create", name="M" * 300))
        self.assertEqual(set(bpy.data.materials.keys()), before)


class TestUpdate(MaterialTestCase):
    def setUp(self):
        super().setUp()
        run("material.create", name="T_paint", base_color="#FF0000", roughness=0.3)
        run("object.create", objects=[{"type": "cube", "name": "T_u1"}, {"type": "cube", "name": "T_u2"}])

    def values(self):
        node = bpy.data.materials["T_paint"].node_tree.nodes["Principled BSDF"]
        return [round(node.inputs[k].default_value, 6) for k in ("Metallic", "Roughness", "Alpha")]

    def test_changes_only_given_values(self):
        run("material.assign", material="T_paint", objects=["T_u1"])  # one user: not shared
        r = run("material.update", name="T_paint", roughness=0.8)
        self.assertEqual((r["material"]["roughness"], r["material"]["base_color_hex"]), (0.8, "#FF0000"))
        self.assertEqual(self.values(), [0.0, 0.8, 1.0])
        self.assertAlmostEqual(bpy.data.materials["T_paint"].roughness, 0.8, places=6)
        self.assertTrue(r["undo_step"])
        self.assertNotIn("changed_shared", r)

    def test_refusals(self):
        self.assertIn("at least one", fails("material.update", name="T_paint"))
        self.assertIn("did you mean ['T_paint']", fails("material.update", name="T_pain", roughness=0.1))
        self.assertIn("true or false", fails("material.update", name="T_paint", roughness=0.1, allow_shared="yes"))
        self.assertEqual(self.values(), [0.0, 0.3, 1.0])

    def test_shared_material_needs_allow_shared(self):
        run("material.assign", material="T_paint", objects=["T_u1", "T_u2"])
        msg = fails("material.update", name="T_paint", base_color="#00FF00")
        self.assertIn("is shared: objects ['T_u1', 'T_u2']", msg)
        self.assertIn("Nothing was changed", msg)
        self.assertEqual(run("material.update", name="T_paint", roughness=0.3, allow_shared=True)["changed_shared"],
                         {"objects": ["T_u1", "T_u2"], "other_users": []})

    def test_material_used_only_by_a_node_group_is_shared(self):
        group = bpy.data.node_groups.new("T_group", "GeometryNodeTree")
        self.addCleanup(bpy.data.node_groups.remove, group)
        group.nodes.new("GeometryNodeSetMaterial").inputs["Material"].default_value = bpy.data.materials["T_paint"]
        bpy.data.objects["T_u2"].modifiers.new("T_gn", "NODES").node_group = group  # the group is in use
        msg = fails("material.update", name="T_paint", roughness=0.1)
        self.assertIn("is shared: objects [], other users [\"GeometryNodeTree 'T_group'\"]", msg)
        self.assertEqual(self.values(), [0.0, 0.3, 1.0])

    def test_asset_is_shared_even_on_no_object(self):
        bpy.data.materials["T_paint"].asset_mark()
        self.assertIn("marked as an asset", fails("material.update", name="T_paint", roughness=0.1))

    def test_orphan_mesh_left_by_a_delete_is_not_a_user(self):
        run("material.assign", material="T_paint", objects=["T_u1", "T_u2"])
        mesh = bpy.data.objects["T_u2"].data
        bpy.data.objects.remove(bpy.data.objects["T_u2"])  # what a delete leaves: an unused mesh until saving
        self.addCleanup(bpy.data.meshes.remove, mesh)
        r = run("material.update", name="T_paint", roughness=0.1)
        self.assertEqual(r["material"]["objects"], ["T_u1"])
        self.assertNotIn("changed_shared", r)

    def test_connected_input_is_refused_all_or_nothing(self):
        tree = bpy.data.materials["T_paint"].node_tree
        tex = tree.nodes.new("ShaderNodeTexChecker")
        tree.links.new(tex.outputs["Color"], tree.nodes["Principled BSDF"].inputs["Base Color"])
        msg = fails("material.update", name="T_paint", base_color="#00FF00", roughness=0.9)
        self.assertIn("['Base Color'", msg)
        self.assertEqual(self.values(), [0.0, 0.3, 1.0])  # roughness was not changed either
        self.assertIn("connected to node", run("material.update", name="T_paint", roughness=0.9)["material"]["base_color"])

    def test_other_surface_is_refused(self):
        tree = bpy.data.materials["T_paint"].node_tree
        diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
        tree.links.new(diffuse.outputs["BSDF"], tree.nodes["Material Output"].inputs["Surface"])
        self.assertIn("not straight from a Principled BSDF", fails("material.update", name="T_paint", roughness=0.1))


class TestAssign(MaterialTestCase):
    def setUp(self):
        super().setUp()
        run("material.create", name="T_paint", base_color="#FF0000")
        run("object.create", objects=[{"type": "cube", "name": "T_a"}, {"type": "cylinder", "name": "T_b"}])

    def test_many_objects_without_slots(self):
        r = run("material.assign", material="T_paint", objects=["T_a", "T_b"])
        self.assertEqual([(o["name"], o["materials"], o["visible_change"]) for o in r["objects"]],
                         [("T_a", ["T_paint"], True), ("T_b", ["T_paint"], True)])
        self.assertTrue(r["undo_step"])
        again = run("material.assign", material="T_paint", objects=["T_a"])
        self.assertFalse(again["undo_step"])
        self.assertIn("already has", again["objects"][0]["note"])

    def test_add_keeps_existing_slots_and_says_it_looks_the_same(self):
        self.two_material_cube("T_two")
        r = run("material.assign", material="T_paint", objects=["T_two"])
        self.assertEqual(slot_names("T_two"), ["T_A", "T_B", "T_paint"])
        self.assertEqual(face_indices("T_two"), [0, 1, 0, 1, 0, 1])
        self.assertFalse(r["objects"][0]["visible_change"])
        self.assertIn("looks the same", r["objects"][0]["note"])
        self.assertNotIn("now_unused", r)

    def test_replace_slot(self):
        self.two_material_cube("T_two")
        r = run("material.assign", material="T_paint", objects=["T_two"], mode="replace_slot", slot=1)
        self.assertEqual(slot_names("T_two"), ["T_A", "T_paint"])
        self.assertTrue(r["objects"][0]["visible_change"])
        self.assertEqual(r["now_unused"], ["T_B"])
        self.two_material_cube("T_flat", indices=(0,) * 6)  # slot 1 exists but no face uses it
        r = run("material.assign", material="T_paint", objects=["T_flat"], mode="replace_slot", slot=1)
        self.assertFalse(r["objects"][0]["visible_change"])

    def test_replace_all_resets_face_indices(self):
        self.two_material_cube("T_two")
        r = run("material.assign", material="T_paint", objects=["T_two"], mode="replace_all")
        self.assertEqual(slot_names("T_two"), ["T_paint"])
        self.assertEqual(face_indices("T_two"), [0] * 6)
        self.assertEqual(r["now_unused"], ["T_A", "T_B"])
        run("material.create", name="T_other")
        run("material.assign", material="T_other", objects=["T_two"])  # a later slot must not bring the split back
        self.assertEqual(face_indices("T_two"), [0] * 6)

    def test_slot_rules(self):
        self.two_material_cube("T_two")
        self.assertIn("no slot 5", fails("material.assign", material="T_paint", objects=["T_two"], mode="replace_slot",
                                         slot=5))
        self.assertIn("needs slot", fails("material.assign", material="T_paint", objects=["T_two"], mode="replace_slot"))
        self.assertIn("only applies", fails("material.assign", material="T_paint", objects=["T_two"], slot=0))
        self.assertIn("one of", fails("material.assign", material="T_paint", objects=["T_two"], mode="swap"))

    def test_all_or_nothing(self):
        self.assertIn("camera object", fails("material.assign", material="T_paint", objects=["T_a", "Camera"]))
        self.assertIn("no object", fails("material.assign", material="T_paint", objects=["T_a", "Nope"]))
        self.assertIn("did you mean", fails("material.assign", material="T_pain", objects=["T_a"]))
        self.assertIn("non-empty list", fails("material.assign", material="T_paint", objects=[]))
        self.assertIn("at most 1000", fails("material.assign", material="T_paint", objects=["T_a"] * 1001))
        self.assertEqual(slot_names("T_a"), [])

    def test_shared_mesh_needs_all_users_or_allow_shared(self):
        run("object.duplicate", name="T_a", new_name="T_link", linked=True)
        msg = fails("material.assign", material="T_paint", objects=["T_a"])
        self.assertIn("{'T_a': ['T_link']}", msg)
        self.assertEqual(slot_names("T_link"), [])
        r = run("material.assign", material="T_paint", objects=["T_a", "T_link"])
        self.assertEqual([o["materials"] for o in r["objects"]], [["T_paint"], ["T_paint"]])
        self.assertEqual([o["visible_change"] for o in r["objects"]], [True, True])  # both, though the mesh is one
        run("material.create", name="T_blue", base_color="#0000FF")
        r = run("material.assign", material="T_blue", objects=["T_a"], mode="replace_all", allow_shared=True)
        self.assertEqual(r["changed_shared"], {"T_a": ["T_link"]})
        self.assertEqual(slot_names("T_link"), ["T_blue"])

    def test_object_in_edit_mode_is_refused(self):
        bpy.context.view_layer.objects.active = bpy.data.objects["T_a"]
        bpy.ops.object.mode_set(mode="EDIT")
        self.addCleanup(bpy.ops.object.mode_set, mode="OBJECT")
        self.assertIn("leave Edit Mode", fails("material.assign", material="T_paint", objects=["T_a"]))

    def test_grease_pencil_material_is_refused(self):
        gp = bpy.data.materials.new("T_gp")
        bpy.data.materials.create_gpencil_data(gp)
        self.assertIn("Grease Pencil", fails("material.assign", material="T_gp", objects=["T_a"]))
