# SPDX-License-Identifier: GPL-3.0-or-later
"""Materials: create, update and assign simple Principled BSDF materials. All-or-nothing, one undo step each.

Colors are given as sRGB, like color pickers and the web: "#RRGGBB" or [r, g, b] from 0 to 1. Blender stores
scene-linear values (what its own RGB fields show); conversion uses Blender's color management.

Shared data is protected: a material used by more than one object (or by other data, or marked as an asset) and
mesh data shared with objects outside the request are refused unless the caller passes allow_shared. That flag
is set by the client, so it is an explicit opt-in, not proof that a person agreed; results always name what was
affected, and every change can be undone with one Ctrl+Z.
"""

import difflib
import re

import bpy
from mathutils import Color

from .base import CommandError, boolean, choice, get_object, number, push_undo, require_local, text
from .objects import TAG

MAX_OBJECTS = 1000
MATERIAL_TYPES = ("MESH", "CURVE", "SURFACE", "FONT", "META")  # object types with material slots handled here
HEX = re.compile(r"#?[0-9A-Fa-f]{6}")
INPUTS = {"base_color": "Base Color", "metallic": "Metallic", "roughness": "Roughness", "alpha": "Alpha"}
COLOR_HELP = "base_color must be '#RRGGBB' or [r, g, b] with values from 0 to 1 (sRGB, e.g. 255 -> 1.0)"


# --- validation ---

def _linear_color(value):
    """sRGB hex or [r, g, b] in 0..1 -> scene-linear (r, g, b)."""
    if isinstance(value, str):
        if not HEX.fullmatch(value):
            raise CommandError(f"{COLOR_HELP}, got {value!r}")
        digits = value.lstrip("#")
        srgb = [int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    elif isinstance(value, (list, tuple)) and len(value) == 3:
        srgb = [float(number(v, f"base_color[{i}]", minimum=0, maximum=1)) for i, v in enumerate(value)]
    else:
        raise CommandError(f"{COLOR_HELP}, got {value!r}")
    return tuple(Color(srgb).from_srgb_to_scene_linear())


def _values(base_color, metallic, roughness, alpha):
    """Validated values to set, keyed like INPUTS; only the ones given."""
    out = {}
    if base_color is not None:
        out["base_color"] = _linear_color(base_color)
    for key, value in (("metallic", metallic), ("roughness", roughness), ("alpha", alpha)):
        if value is not None:
            out[key] = float(number(value, key, minimum=0, maximum=1))
    return out


def get_material(name, label="material"):
    text(name, label)
    mat = bpy.data.materials.get(name)
    if mat is None:
        close = difflib.get_close_matches(name, [m.name for m in bpy.data.materials], n=3)
        hint = f"; did you mean {close}?" if close else ""
        raise CommandError(f"{label}: no material named {name!r}{hint}")
    return mat


def _principled(mat):
    """The Principled BSDF connected straight to the active Material Output's Surface, or a CommandError."""
    tree = mat.node_tree
    out = tree.get_output_node("ALL") if tree else None
    if out is None:
        raise CommandError(f"material {mat.name!r} has no active Material Output node; not changed")
    links = out.inputs["Surface"].links
    node = links[0].from_node if links else None
    if node is None or node.type != "BSDF_PRINCIPLED":
        source = f"a {node.bl_label!r} node" if node else "nothing"
        raise CommandError(f"the surface of material {mat.name!r} comes from {source}, not straight from a "
                           "Principled BSDF; this tool only edits that simple setup. Not changed")
    return node


# --- reading ---

def _srgb_hex(linear):
    srgb = Color(linear).from_scene_linear_to_srgb()
    exact = all(-1e-6 <= c <= 1 + 1e-6 for c in srgb)
    return "#" + "".join(f"{round(min(max(c, 0.0), 1.0) * 255):02X}" for c in srgb), exact


def _users(mat):
    """(objects using the material, other users): other users are non-object data such as node groups, and
    'asset' when it is marked as an asset that other files may link. Data nothing uses (users == 0, such as the
    mesh a deleted object leaves until the file is saved) is ignored."""
    ids = {i for i in bpy.data.user_map(subset={mat}).get(mat, set()) if i.users > 0}
    live = [o for o in bpy.data.objects if o.users > 0]
    object_data = {o.data for o in live if o.data is not None}
    objects = sorted(o.name for o in live if o in ids or (o.data is not None and o.data in ids))
    others = sorted(f"{type(i).__name__} {i.name!r}" for i in ids
                    if not isinstance(i, bpy.types.Object) and i not in object_data)
    if mat.asset_data is not None:
        others.append("marked as an asset (other files may link it)")
    return objects, others


def _is_shared(objects, others):
    """Changing it would reach more than one object, or anything that is not an object (node groups, assets)."""
    return len(objects) > 1 or bool(others)


def material_summary(mat):
    objects, others = _users(mat)
    out = {"name": mat.name, "objects": objects, "created_by_assistant": bool(mat.get(TAG))}
    if others:
        out["other_users"] = others
    try:
        node = _principled(mat)
    except CommandError as exc:
        out["principled_bsdf"] = str(exc)
        return out
    for key, socket_name in INPUTS.items():
        socket = node.inputs[socket_name]
        if socket.is_linked:
            out[key] = f"connected to node {socket.links[0].from_node.name!r}"
        elif key == "base_color":
            linear = tuple(socket.default_value)[:3]
            out["base_color_hex"], exact = _srgb_hex(linear)
            if not exact:
                out["base_color_hex_approximate"] = True
            out["base_color_linear"] = [round(c, 6) for c in linear]
        else:
            out[key] = round(socket.default_value, 6)
    return out


# --- writing ---

def _set(mat, node, values):
    """Set the Principled inputs, and the viewport display values so Solid view shows the change too."""
    if "base_color" in values:
        node.inputs["Base Color"].default_value = (*values["base_color"], 1.0)  # alpha lives in its own input
        mat.diffuse_color = (*values["base_color"], mat.diffuse_color[3])
    if "alpha" in values:
        node.inputs["Alpha"].default_value = values["alpha"]
        mat.diffuse_color[3] = values["alpha"]
    if "metallic" in values:
        node.inputs["Metallic"].default_value = values["metallic"]
        mat.metallic = values["metallic"]
    if "roughness" in values:
        node.inputs["Roughness"].default_value = values["roughness"]
        mat.roughness = values["roughness"]


def create_material(name, base_color=None, metallic=None, roughness=None, alpha=None):
    """A new Principled BSDF material with an unused name. Values not given keep Blender's defaults."""
    text(name, "name")
    if name in bpy.data.materials:
        raise CommandError(f"name: a material named {name!r} already exists; choose another name, or use "
                           "update_material to change it")
    values = _values(base_color, metallic, roughness, alpha)
    mat = bpy.data.materials.new(name)
    try:
        if mat.name != name:
            raise CommandError(f"Blender would name it {mat.name!r} instead of {name!r}; use a shorter name")
        _set(mat, _principled(mat), values)
    except Exception:
        bpy.data.materials.remove(mat)
        raise
    mat[TAG] = True
    return {"material": material_summary(mat),
            "note": "not used by any object yet: assign it with assign_material (an unused material is discarded "
                    "when the file is saved and reopened)",
            "undo_step": push_undo(f"AI Blender Studio: create material {name}")}


def update_material(name, base_color=None, metallic=None, roughness=None, alpha=None, allow_shared=False):
    """Change the Principled BSDF values of one material. Refused, with the list of users, when the material is
    shared (see the module docstring) unless allow_shared is true."""
    boolean(allow_shared, "allow_shared")
    values = _values(base_color, metallic, roughness, alpha)
    if not values:
        raise CommandError("give at least one of base_color, metallic, roughness, alpha")
    mat = get_material(name, "name")
    require_local(mat)
    node = _principled(mat)
    connected = [INPUTS[k] for k in values if node.inputs[INPUTS[k]].is_linked]
    if connected:
        raise CommandError(f"{connected} of material {mat.name!r} are connected to other nodes (for example a "
                           "texture), so a value would have no effect. Nothing was changed")
    objects, others = _users(mat)
    shared = _is_shared(objects, others)
    if shared and not allow_shared:
        raise CommandError(
            f"material {mat.name!r} is shared: objects {objects}" + (f", other users {others}" if others else "")
            + ". Changing it changes all of them. Nothing was changed. Ask the person first; to change it everywhere "
            "pass allow_shared=true, or create a new material and assign it only where it is wanted")
    _set(mat, node, values)
    result = {"material": material_summary(mat), "undo_step": push_undo(f"AI Blender Studio: update material {mat.name}")}
    if shared:
        result["changed_shared"] = {"objects": objects, "other_users": others}
    return result


def _slot_shows(obj, index):
    """Whether any face (or spline/character) uses material slot `index`; out-of-range indices use the last slot."""
    count = len(obj.material_slots)
    data = obj.data
    if isinstance(data, bpy.types.Mesh):
        attr = data.attributes.get("material_index")
        if attr is None or not data.polygons:
            used = {0}
        else:
            values = [0] * len(data.polygons)
            attr.data.foreach_get("value", values)
            used = set(values)
    elif isinstance(data, bpy.types.TextCurve):
        used = {c.material_index for c in data.body_format} or {0}
    elif isinstance(data, bpy.types.Curve):
        used = {s.material_index for s in data.splines} or {0}
    else:
        return index == 0
    return index in {min(i, count - 1) for i in used}


def _reset_indices(data):
    """Every face (spline, character) back to slot 0, so old splits cannot come back when slots are added later."""
    if isinstance(data, bpy.types.Mesh):
        attr = data.attributes.get("material_index")
        if attr is not None:
            data.attributes.remove(attr)
    elif isinstance(data, bpy.types.TextCurve):
        for c in data.body_format:
            c.material_index = 0
    elif isinstance(data, bpy.types.Curve):
        for s in data.splines:
            s.material_index = 0


def assign_material(material, objects, mode="add", slot=None, allow_shared=False):
    """Give objects a material. add (default): keep every existing slot and append one (only an object without
    slots changes how it looks); replace_slot: put it into slot `slot`; replace_all: the object ends with this
    one material on every face. All names are checked first: one problem changes nothing."""
    choice(mode, "mode", ("add", "replace_slot", "replace_all"))
    boolean(allow_shared, "allow_shared")
    if mode == "replace_slot":
        if slot is None:
            raise CommandError("mode 'replace_slot' needs slot (0 is the first slot)")
        number(slot, "slot", minimum=0, integer=True)
    elif slot is not None:
        raise CommandError("slot only applies to mode 'replace_slot'")
    if not isinstance(objects, list) or not objects or not all(isinstance(n, str) for n in objects):
        raise CommandError("objects must be a non-empty list of object names")
    if len(objects) > MAX_OBJECTS:
        raise CommandError(f"at most {MAX_OBJECTS} objects per call, got {len(objects)}")
    mat = get_material(material)
    if mat.is_grease_pencil:
        raise CommandError(f"{mat.name!r} is a Grease Pencil material; it cannot go on these objects")
    objs = [get_object(n) for n in dict.fromkeys(objects)]
    requested = set(objs)
    by_data = {}  # built once: a scan per requested object would stall Blender on large files
    for o in bpy.data.objects:
        if o.data is not None and o.users > 0:
            by_data.setdefault(o.data, []).append(o)
    shared = {}
    for obj in objs:
        if obj.type not in MATERIAL_TYPES:
            raise CommandError(f"{obj.name!r} is a {obj.type.lower()} object; materials go on mesh, curve, surface, "
                               "text and metaball objects")
        require_local(obj)
        require_local(obj.data, "its data")
        if obj.mode == "EDIT":
            raise CommandError(f"{obj.name!r} is in Edit Mode; leave Edit Mode first (Tab)")
        if mode == "replace_slot" and slot >= len(obj.material_slots):
            raise CommandError(f"{obj.name!r} has {len(obj.material_slots)} material slot(s), so there is no slot "
                               f"{slot}; use mode 'add' to add one")
        if not (mode == "replace_slot" and obj.material_slots[slot].link == "OBJECT"):  # else the data changes
            others = sorted(o.name for o in by_data.get(obj.data, ()) if o not in requested)
            if others:
                shared[obj.name] = others
    if shared and not allow_shared:
        raise CommandError(
            f"these objects share their data with objects not in the list: {shared}; the material would change on "
            "those too. Nothing was changed. Ask the person first; then include them or pass allow_shared=true")

    before = {m for o in objs for m in (s.material for s in o.material_slots) if m is not None and m != mat}
    had_slots = {o.name: len(o.material_slots) for o in objs}  # before any change: objects may share data
    had_mat = {o.name: any(s.material == mat for s in o.material_slots) for o in objs}
    done, results, changed = set(), [], False
    for obj in objs:
        had = had_slots[obj.name]
        entry = {"name": obj.name}
        if mode == "add":
            if had_mat[obj.name]:
                entry.update(visible_change=False, note=f"already has {mat.name!r}; nothing changed")
            else:
                if obj.data not in done:
                    obj.data.materials.append(mat)
                    changed = True
                entry["visible_change"] = had == 0
                if had:
                    entry["note"] = (f"added as slot {had}; its faces still use their existing slots, so it looks "
                                     "the same. Use mode replace_slot or replace_all to change how it looks")
        elif mode == "replace_slot":
            if obj.material_slots[slot].material != mat:
                obj.material_slots[slot].material = mat
                changed = True
            entry["visible_change"] = _slot_shows(obj, slot)
            if not entry["visible_change"]:
                entry["note"] = f"no face uses slot {slot}, so it looks the same"
        else:
            if obj.data not in done:
                obj.data.materials.clear()
                obj.data.materials.append(mat)
                _reset_indices(obj.data)
                changed = True
            entry["visible_change"] = True
        done.add(obj.data)
        entry["materials"] = [s.material.name if s.material else None for s in obj.material_slots]
        results.append(entry)

    result = {"material": mat.name, "mode": mode, "objects": results,
              "undo_step": push_undo(f"AI Blender Studio: assign {mat.name} to {len(objs)} object(s)") if changed
              else False}
    if shared:
        result["changed_shared"] = shared
    unused = sorted(m.name for m in before if m.users == 0)
    if unused:
        result["now_unused"] = unused
        result["note"] = ("these materials are no longer used by anything and are discarded when the file is saved "
                          "and reopened; Ctrl+Z brings them back")
    return result
