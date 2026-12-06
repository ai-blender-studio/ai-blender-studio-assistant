# SPDX-License-Identifier: GPL-3.0-or-later
"""apply_transform and requests that wait for a person's confirmation in Blender."""

import time
import unittest
from unittest import mock

import bpy
from mathutils import Vector

from blender_studio_assistant import commands, draw_requests, pending
from test_objects import ObjectTestCase, close, fails, run


def world_vertices(obj):
    return [tuple(round(c, 5) for c in obj.matrix_world @ v.co) for v in obj.data.vertices]


class TestApplyTransform(ObjectTestCase):
    def setUp(self):
        super().setUp()
        pending.clear()
        self.addCleanup(pending.clear)
        run("object.create", objects=[{"type": "cube", "name": "T_apply", "dimensions": [1, 1, 1]}])
        run("object.transform", name="T_apply", location=[1, 2, 3], rotation_deg=[0, 0, 30], scale=[2, 1, 3])

    def test_request_changes_nothing_until_confirmed(self):
        before = world_vertices(bpy.data.objects["T_apply"])
        r = run("object.apply_transform", name="T_apply")
        self.assertEqual(r["status"], "awaiting_confirmation")
        self.assertIn("person must confirm", r["how_to_confirm"])
        self.assertTrue(close(r["preview"]["after"]["scale"], [1, 1, 1]))
        obj = bpy.data.objects["T_apply"]
        self.assertTrue(close(obj.scale, [2, 1, 3]))  # untouched
        self.assertEqual(world_vertices(obj), before)
        status = run("request.status", request_id=r["request_id"])
        self.assertEqual(status["status"], "awaiting_confirmation")

    def test_confirm_applies_and_object_looks_the_same(self):
        before = world_vertices(bpy.data.objects["T_apply"])
        rid = run("object.apply_transform", name="T_apply")["request_id"]
        req = pending.confirm(rid)  # what the Confirm button does
        self.assertEqual(req.status, "executed", req.error)
        obj = bpy.data.objects["T_apply"]
        self.assertTrue(close(obj.location, [0, 0, 0]))
        self.assertTrue(close(obj.rotation_euler, [0, 0, 0]))
        self.assertTrue(close(obj.scale, [1, 1, 1]))
        self.assertEqual(world_vertices(obj), before)
        status = run("request.status", request_id=rid)
        self.assertEqual(status["status"], "executed")
        self.assertTrue(status["result"]["undo_step"])
        self.assertIn("Confirm operator", status["confirmed_via"])
        self.assertIn("any Python running in this Blender", status["confirmed_via"])  # no overclaiming

    def test_apply_scale_only_keeps_the_rest(self):
        before = world_vertices(bpy.data.objects["T_apply"])
        rid = run("object.apply_transform", name="T_apply", location=False, rotation=False)["request_id"]
        self.assertEqual(pending.confirm(rid).status, "executed")
        obj = bpy.data.objects["T_apply"]
        self.assertTrue(close(obj.location, [1, 2, 3]))
        self.assertTrue(close(obj.scale, [1, 1, 1]))
        self.assertEqual(world_vertices(obj), before)

    def test_apply_rotation_only_with_nonuniform_scale(self):
        before = world_vertices(bpy.data.objects["T_apply"])
        rid = run("object.apply_transform", name="T_apply", location=False, scale=False)["request_id"]
        self.assertEqual(pending.confirm(rid).status, "executed")
        self.assertEqual(world_vertices(bpy.data.objects["T_apply"]), before)

    def test_cancel(self):
        rid = run("object.apply_transform", name="T_apply")["request_id"]
        self.assertEqual(run("request.cancel", request_id=rid)["status"], "cancelled")
        self.assertTrue(close(bpy.data.objects["T_apply"].scale, [2, 1, 3]))
        self.assertIn("not waiting", str(self._confirm_error(rid)))

    def test_expiry(self):
        rid = run("object.apply_transform", name="T_apply")["request_id"]
        with mock.patch.object(time, "monotonic", return_value=time.monotonic() + pending.EXPIRY_SECONDS + 1):
            self.assertEqual(run("request.status", request_id=rid)["status"], "expired")
        self.assertIn("not waiting", str(self._confirm_error(rid)))

    def test_caller_deadline(self):
        rid = run("object.apply_transform", name="T_apply", expires_in=50)["request_id"]
        with mock.patch.object(time, "monotonic", return_value=time.monotonic() + 51):
            self.assertEqual(run("request.status", request_id=rid)["status"], "expired")
        self.assertIn("at least 1", fails("object.apply_transform", name="T_apply", expires_in=0))

    def test_opening_another_file_cancels_waiting_requests(self):
        rid = run("object.apply_transform", name="T_apply")["request_id"]
        pending.on_load_pre(None)  # what Blender calls before File > Open / New
        status = run("request.status", request_id=rid)
        self.assertEqual(status["status"], "cancelled")
        self.assertIn("another file was opened", status["error"])
        self.assertTrue(close(bpy.data.objects["T_apply"].scale, [2, 1, 3]))

    def test_object_changed_while_waiting(self):
        rid = run("object.apply_transform", name="T_apply")["request_id"]
        run("object.transform", name="T_apply", location=[5, 5, 5])
        req = pending.confirm(rid)
        self.assertEqual(req.status, "failed")
        self.assertIn("was moved after the request", req.error)
        self.assertTrue(close(bpy.data.objects["T_apply"].scale, [2, 1, 3]))

    def _enter_edit_mode(self):
        bpy.context.view_layer.objects.active = bpy.data.objects["T_apply"]
        bpy.ops.object.mode_set(mode="EDIT")
        self.addCleanup(bpy.ops.object.mode_set, mode="OBJECT")

    def _assert_untouched(self, before):
        bpy.ops.object.mode_set(mode="OBJECT")
        obj = bpy.data.objects["T_apply"]
        self.assertTrue(close(obj.scale, [2, 1, 3]))
        self.assertEqual(world_vertices(obj), before)

    def test_object_in_edit_mode_is_refused(self):
        # Regression: applying in Edit Mode used to be accepted, and leaving Edit Mode then wrote the old edit
        # mesh over the rewritten one, shrinking the object in a way Ctrl+Z could not undo.
        before = world_vertices(bpy.data.objects["T_apply"])
        self._enter_edit_mode()
        self.assertIn("is in Edit Mode; apply_transform only works in Object Mode",
                      fails("object.apply_transform", name="T_apply"))
        self.assertEqual(pending.waiting(), [])
        self._assert_untouched(before)

    def test_edit_mode_entered_while_waiting(self):
        before = world_vertices(bpy.data.objects["T_apply"])
        rid = run("object.apply_transform", name="T_apply")["request_id"]
        self._enter_edit_mode()
        req = pending.confirm(rid)  # the request checks the object again when confirmed
        self.assertEqual(req.status, "failed")
        self.assertIn("only works in Object Mode", req.error)
        self._assert_untouched(before)

    def test_no_change_needed(self):
        run("object.create", objects=[{"type": "cube", "name": "T_clean"}])
        self.assertEqual(run("object.apply_transform", name="T_clean")["status"], "no_change")
        self.assertEqual(pending.waiting(), [])

    def test_refusals(self):
        self.assertIn("mesh objects only", fails("object.apply_transform", name="Camera"))
        self.assertIn("choose at least one", fails("object.apply_transform", name="T_apply", location=False,
                                                    rotation=False, scale=False))
        self.assertIn("true or false", fails("object.apply_transform", name="T_apply", scale="yes"))
        obj = bpy.data.objects["T_apply"]
        twin = obj.copy()  # shares the mesh
        bpy.context.scene.collection.objects.link(twin)
        self.assertIn("shared by 2 users", fails("object.apply_transform", name="T_apply"))
        bpy.data.objects.remove(twin)
        run("object.create", objects=[{"type": "cube", "name": "T_child"}])
        bpy.data.objects["T_child"].parent = obj
        self.assertIn("has children", fails("object.apply_transform", name="T_apply"))
        bpy.data.objects["T_child"].parent = None
        obj.scale = (-1, 1, 1)
        self.assertIn("mirrored", fails("object.apply_transform", name="T_apply"))
        self.assertEqual(pending.waiting(), [])

    def test_socket_cannot_confirm(self):
        self.assertFalse([c for c in commands.COMMANDS if "confirm" in c])
        self.assertIn("unknown command", commands.dispatch("request.confirm", {"request_id": "x"})[1]["message"])
        self.assertIn("no request 'nope'", fails("request.status", request_id="nope"))

    def test_too_many_waiting(self):
        for _ in range(pending.MAX_WAITING):
            run("object.apply_transform", name="T_apply")
        self.assertIn("already waiting", fails("object.apply_transform", name="T_apply"))

    def test_panel_draws_waiting_requests(self):
        run("object.apply_transform", name="T_apply")
        layout = FakeLayout()
        draw_requests(layout)
        self.assertIn("Apply location, rotation, scale of 'T_apply'", layout.texts)
        self.assertEqual(sorted(layout.operators), ["bsa.request_cancel", "bsa.request_confirm"])
        self.assertTrue(all(op.request_id for op in layout.operator_props))

    def _confirm_error(self, rid):
        try:
            pending.confirm(rid)
        except Exception as exc:
            return exc
        return None


class FakeLayout:
    """Records what a panel draws, so drawing can be tested without a window."""

    def __init__(self, root=None):
        self.root = root or self
        if root is None:
            self.texts, self.operators, self.operator_props = [], [], []

    def box(self):
        return FakeLayout(self.root)

    column = row = lambda self, **_kw: FakeLayout(self.root)

    def label(self, text="", **_kw):
        self.root.texts.append(text)

    def operator(self, idname, **_kw):
        self.root.operators.append(idname)
        props = type("Props", (), {"request_id": ""})()
        self.root.operator_props.append(props)
        return props
