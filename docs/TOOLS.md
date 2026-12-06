# Tool reference (v0.2.0)

AI Blender Studio Assistant gives an MCP client **22 tools**. Each one forwards to one fixed command in the Blender
add-on; there is no tool that runs arbitrary Python. This page lists every parameter, its default and accepted
values, what comes back, and when a call is refused.

- [Conventions that apply to every tool](#conventions)
- [Undo, confirmation and shared data](#undo-confirmation-and-shared-data)
- [Errors](#errors)
- Tools: [connection and inspection](#connection-and-inspection) ·
  [objects](#objects) · [organizing](#organizing) · [materials](#materials) · [cameras](#cameras) ·
  [lights](#lights)
- [Wire protocol (for other clients)](#wire-protocol-for-other-clients)

| Tool | Changes the scene | Needs Confirm in Blender | Purpose |
|---|---|---|---|
| [`ping`](#ping) | no | no | Check the connection, report versions |
| [`inspect_scene`](#inspect_scene) | no | no | Overview of a scene |
| [`get_object`](#get_object) | no | no | Everything about one object |
| [`create_objects`](#create_objects) | adds | no | 1–50 mesh primitives at exact sizes |
| [`transform_object`](#transform_object) | yes | no | Move, rotate, scale one object |
| [`apply_transform`](#apply_transform) | yes | **yes** | Bake rotation/scale/location into the mesh |
| [`select_objects`](#select_objects) | selection only | no | Select objects, set the active one |
| [`rename_object`](#rename_object) | yes | no | Rename one object |
| [`duplicate_object`](#duplicate_object) | adds | no | Copy one object (independent or linked) |
| [`delete_objects`](#delete_objects) | yes | **yes** | Delete 1–100 objects |
| [`create_collection`](#create_collection) | adds | no | New collection |
| [`rename_collection`](#rename_collection) | yes | no | Rename a collection |
| [`move_to_collection`](#move_to_collection) | yes | no | Move or link objects into a collection |
| [`create_material`](#create_material) | adds | no | New Principled BSDF material |
| [`update_material`](#update_material) | yes | no | Change color, metallic, roughness, alpha |
| [`assign_material`](#assign_material) | yes | no | Give objects a material |
| [`create_camera`](#create_camera) | adds | no | New camera |
| [`set_camera`](#set_camera) | yes | no | Lens, type, clipping, scene camera |
| [`frame_camera`](#frame_camera) | yes | no | Aim and fit a camera on objects from a standard view |
| [`create_light`](#create_light) | adds | no | New point, sun, spot or area light |
| [`update_light`](#update_light) | yes | no | Power, color, size, direction, type settings |
| [`create_three_point_lighting`](#create_three_point_lighting) | adds | no | Key, fill and rim lights around a product |

The "changes the scene" column matches each tool's MCP annotations: read-only tools are marked
`readOnlyHint`, tools that change existing data `destructiveHint` (in MCP's sense: "changes something that already
exists", not "cannot be undone"). Clients can use these to ask you before a call.

## Conventions

- **Units:** meters for sizes and positions (15 cm = `0.15`), degrees for angles, watts for light power (sun:
  W/m²). The scene's unit scale is not applied; results warn when it is not 1.
- **Axes:** Blender's: Z is up; seen from the front view, +X is right and −Y points toward the viewer.
- **Names:** objects, collections, materials and cameras are addressed by their exact name, looked up again on
  every call. New names must be unused: a call is refused rather than getting a silent `.001`. Misspelled names
  get suggestions ("did you mean ['Bottle Body']?").
- **Colors:** `"#RRGGBB"` (the `#` is optional) or `[r, g, b]` with values from 0 to 1. **Both are sRGB**, like
  color pickers and the web (`255` → `1.0`). Blender stores scene-linear values, which is what its own RGB fields
  display; results show both (`*_hex` and `*_linear`). Conversion uses Blender's color management.
- **All or nothing:** every input is checked before anything changes. If one object name in a list is unknown,
  nothing happens to the others.
- **Data from other .blend files** (linked libraries) is refused: it cannot be changed here.
- **Things that would undo a change:** a change is refused when constraints, keyframes, drivers, an animated or
  constrained parent, or (for the scene camera) timeline markers would replace it at the next frame change.
- **Edit Mode:** the tools are designed for Object Mode. `apply_transform` refuses an object in any other mode
  and `assign_material` refuses one in Edit Mode. `delete_objects` deletes an object in Edit Mode, and Ctrl+Z
  brings it back in Edit Mode with its unsaved edits (tested in a real Blender window). The other tools do not
  check the mode.

## Undo, confirmation and shared data

**Undo.** Every call that changes the scene adds **exactly one undo step** and says so in its result
(`"undo_step": true`). Ctrl+Z in Blender takes it back. A call that changes nothing (for example renaming to the
same name) adds none (`"undo_step": false`). A refused call adds none. This is tested in a real Blender window for
every tool, and for a 17-step workflow undone and redone one step at a time.

**Confirmation.** Two tools rewrite or remove data: `apply_transform` and `delete_objects`. They do not act when
called. They create a request in Blender, shown in a popup and in the sidebar (**N › Studio Assistant**), with a
preview of what will happen. Only a person clicking **Confirm** in Blender runs it. The tool waits up to
`wait_seconds` (default 45, maximum 600) and returns:

| `status` | Meaning |
|---|---|
| `executed` | Confirmed and done; `result` holds the outcome (with `undo_step`) |
| `cancelled` | Someone clicked Cancel in Blender, or another file was opened; nothing changed |
| `not_confirmed` | Nobody answered in time; the request was cancelled and nothing changed |
| `failed` | Confirmed, but the scene changed meanwhile (for example an object disappeared), so nothing was done; `error` says why |
| `no_change` | (`apply_transform` only) there was nothing to apply |

The request also expires in Blender a few seconds after the tool stops waiting, so it cannot be confirmed later
without the client knowing. These two tools are **refused** while add-ons that run arbitrary Python for AI
clients are enabled in that Blender (ahujasid's Blender MCP, Blender Lab MCP), because those could click Confirm
instead of you. See [SECURITY.md](../SECURITY.md#confirmation-in-blender) for exactly what this does and does not
guarantee.

**Shared data.** A change that would also change other objects is refused unless the call passes
`allow_shared: true`: a material used by more than one object, by a node group or marked as an asset; mesh data
shared with objects not in the list; camera or light data shared with other cameras or lights. The refusal lists
everything affected. `allow_shared` is set by the AI client; it is an explicit opt-in, **not** proof that a person
agreed. The tool descriptions tell the client to pass it only after you agreed. Results list everything that was
changed (`changed_shared`).

## Errors

| Error | Meaning |
|---|---|
| `CommandError: …` | Blender understood the request but something was wrong (a value, a name, a refusal). The message says what and how to fix it. Nothing changed. |
| Input validation error (from the MCP server) | A value did not match the tool's schema (for example a color like `"red"`); it never reached Blender. |
| `AuthError: …` | The shared password did not match. See [INSTALL.md](INSTALL.md#troubleshooting). |
| `Blender is not listening …` / `did not answer …` | Connection problems; see [INSTALL.md](INSTALL.md#troubleshooting). |
| Any other error type | A bug in the add-on. It includes a Python traceback; please [report it](https://github.com/ai-blender-studio/ai-blender-studio-assistant/issues). |

---

## Connection and inspection

### `ping`

Read-only. Checks the connection and reports versions; include its output in bug reports. No parameters.

```json
{"pong": true, "protocol": 2, "addon_version": "0.2.0", "blender_version": "5.3.0",
 "background": false, "mcp_server_version": "0.2.0"}
```

`background` is true when Blender runs without a UI (`blender --background`). `addon_version` and
`mcp_server_version` should be equal; they are released together.

### `inspect_scene`

Read-only. An overview of one scene.

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `scene` | string | the current scene | an existing scene name |
| `include_objects` | boolean | `true` | include per-object summaries |
| `limit` | integer | `200` | ≥ 0, the most object summaries returned |

Result (shortened, Blender's default scene):

```json
{"scene": "Scene", "file": null, "unsaved_changes": false,
 "frame": {"start": 1, "end": 250, "current": 1, "fps": 24},
 "units": {"system": "METRIC", "length_unit": "METERS", "scale_length": 1.0},
 "render_engine": "BLENDER_EEVEE", "camera": "Camera", "object_count": 3,
 "objects_by_type": {"MESH": 1, "LIGHT": 1, "CAMERA": 1},
 "collections": {"name": "Scene Collection", "objects": 0, "children": [{"name": "Collection", "objects": 3, "children": []}]},
 "objects": [{"name": "Cube", "type": "MESH", "data": "Cube", "parent": null, "collections": ["Collection"],
              "location": [0.0, 0.0, 0.0], "rotation_euler": [0.0, 0.0, 0.0], "rotation_deg": [0.0, 0.0, 0.0],
              "rotation_mode": "XYZ", "scale": [1.0, 1.0, 1.0], "dimensions": [2.0, 2.0, 2.0],
              "materials": ["Material"], "hide_viewport": false, "hide_render": false}],
 "objects_truncated": false}
```

Refused: an unknown `scene`, a negative `limit`.

### `get_object`

Read-only. Everything about one object.

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | an object in the current scene |

Returns the summary fields shown under `inspect_scene` plus `world_location`, `world_bounds` (`min`, `max`),
`children`, `visible`, `selected`, `active`, `created_by_assistant` (true for objects these tools made),
`modifiers`, and for meshes `mesh` (vertices, edges, faces, UV layers, shape keys, users), for cameras `camera`
(type, lens, sensor, clipping, whether it is the scene camera), for lights `light` (type, power, color, radius,
and the spot, area or sun settings). Material values are not included yet (only material names).

---

## Objects

### `create_objects`

Adds 1–50 mesh primitives at exact sizes, all or none. The size is built into the mesh, so the object's scale
stays 1.

`objects` is a list of 1–50 entries, each:

| Field | Type | Default | Accepted |
|---|---|---|---|
| `type` | string | required | `cube`, `uv_sphere`, `cylinder`, `cone`, `plane` |
| `name` | string | Blender's (`Cube`, `Sphere`, `Cylinder`, `Cone`, `Plane`, with `.001` if taken) | must be unused when given |
| `dimensions` | [x, y, z] meters | `[2, 2, 2]` (plane `[2, 2, 0]`) | every size > 0; a plane needs z = 0 |
| `location` | [x, y, z] meters | `[0, 0, 0]` | center position |
| `rotation_deg` | [x, y, z] degrees | `[0, 0, 0]` | |
| `collection` | string | the active collection | an existing collection |
| `segments` | integer | `32` | 3–256; `uv_sphere`, `cylinder`, `cone` only |
| `rings` | integer | `16` | 2–256; `uv_sphere` only |

Unknown fields are refused. Returns each new object's real name and transform (read the names from here when you
did not give one), `undo_step`, and `warnings` (for example a scene unit scale other than 1).

```json
{"objects": [{"type": "cylinder", "name": "Bottle", "dimensions": [0.05, 0.05, 0.15], "location": [0, 0, 0.075]}]}
```

### `transform_object`

Move, rotate or scale one object.

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | an object |
| `location` | [x, y, z] meters | unchanged | |
| `rotation_deg` | [x, y, z] degrees | unchanged | |
| `scale` | number or [x, y, z] | unchanged | no zero values; one number scales uniformly |
| `mode` | string | `absolute` | `absolute` sets the values; `relative` adds location and rotation and multiplies scale |

Give at least one of `location`, `rotation_deg`, `scale`. Values are in the object's parent space (world space
for objects without a parent). Example: move 20 cm to the right: `{"name": "Bottle", "location": [0.2, 0, 0],
"mode": "relative"}`.

### `apply_transform`

**Needs Confirm in Blender.** Bakes the object's location, rotation and/or scale into its mesh, like Ctrl+A: the
object looks the same, its mesh vertices are rewritten and those transform values reset.

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | a mesh object |
| `location` | boolean | `true` | apply location |
| `rotation` | boolean | `true` | apply rotation |
| `scale` | boolean | `true` | apply scale |
| `wait_seconds` | integer | `45` | 0–600 |

The preview shows the transform before and after and the number of vertices. Refused: not a mesh, an object not in
Object Mode (for example in Edit Mode), a mesh shared with other objects, an object with children, zero or
negative (mirrored) scale, linked data, code-running AI add-ons enabled. If the object is moved, or put in Edit
Mode, while the request waits, the confirmed request fails instead of applying.
Example: bake a cap's scale but keep its position: `{"name": "Bottle Cap", "location": false}`.

### `select_objects`

Selection only (it still adds one undo step, as selecting does in Blender).

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `names` | list of strings | required | up to 1000 objects; an empty list with `replace` deselects everything |
| `active` | string | unchanged | one of `names` |
| `mode` | string | `replace` | `replace` deselects everything else first; `add` keeps the current selection |

Refused: an unknown name (nothing changes), objects not in the current view layer.

### `rename_object`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | an object |
| `new_name` | string | required | unused, no control characters, short enough for Blender |

Returns the object and `previous_name`. Renaming to the same name changes nothing.

### `duplicate_object`

Copies one object.

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | an object |
| `new_name` | string | Blender's (`Name.001`) | unused when given |
| `linked` | boolean | `false` | `false` copies the mesh/camera/light data (independent); `true` shares it, like Alt+D |
| `offset` | [x, y, z] meters | `[0, 0, 0]` | moves the copy (in the parent's space if it has a parent) |
| `collection` | string | the source's collections | an existing collection |

Children are not copied; the result says so when there were any.

### `delete_objects`

**Needs Confirm in Blender.** Deletes objects of the current scene, all or none.

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `names` | list of strings | required | 1–100 objects, no duplicates |
| `wait_seconds` | integer | `45` | 0–600 |

The preview lists the objects, which ones were **not** created by these tools, and whether the scene camera is
among them. Refused: an unknown name, objects also used in another scene, objects with children that are not in
the list, linked data, code-running AI add-ons enabled. If an object disappears while the request waits, the
confirmed request fails and nothing is deleted. Ctrl+Z brings deleted objects back, an object deleted in Edit
Mode with its unsaved edits.

---

## Organizing

### `create_collection`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | unused (also not the scene's top collection name) |
| `parent` | string | the scene's top collection | a collection of the current scene |

### `rename_collection`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | a collection of the current scene (not its top collection) |
| `new_name` | string | required | unused |

### `move_to_collection`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `names` | list of strings | required | 1–1000 objects |
| `collection` | string | required | a collection of the current scene |
| `mode` | string | `move` | `move` also takes the objects out of their other collections in this scene; `link` keeps them there too |

Refused: an unknown name (nothing moves); with `move`, taking an object out of a collection that another scene
also uses (it would change that scene too; use `link`, or change that scene yourself).

---

## Materials

All three tools work with **Principled BSDF** materials.

### `create_material`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | unused |
| `base_color` | color | Blender's light grey (`#E7E7E7`) | see [colors](#conventions) |
| `metallic` | number | `0` | 0–1 |
| `roughness` | number | `0.5` | 0–1 |
| `alpha` | number | `1` | 0–1 (1 = opaque) |

The material is not assigned to anything yet (use `assign_material`; an unused material is discarded when the file
is saved and reopened). The viewport display color is set to match, so Solid view shows it too. Example:

```json
{"name": "Gold", "base_color": "#D4AF37", "metallic": 1, "roughness": 0.2}
```

Result: `material` with `base_color_hex`, `base_color_linear`, `metallic`, `roughness`, `alpha`, `objects` using it,
`created_by_assistant`, and `undo_step`.

### `update_material`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | an existing material |
| `base_color`, `metallic`, `roughness`, `alpha` | as above | unchanged | give at least one |
| `allow_shared` | boolean | `false` | see [shared data](#undo-confirmation-and-shared-data) |

Only edits a material whose surface is a Principled BSDF connected straight to the active Material Output.
Refused: another surface setup, an input that is driven by another node (for example a texture; a value would have
no effect), a shared material without `allow_shared`, linked data.

### `assign_material`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `material` | string | required | an existing (non-Grease-Pencil) material |
| `objects` | list of strings | required | 1–1000 mesh, curve, surface, text or metaball objects |
| `mode` | string | `add` | `add`, `replace_slot`, `replace_all` |
| `slot` | integer | — | ≥ 0; required for `replace_slot`, refused otherwise |
| `allow_shared` | boolean | `false` | see [shared data](#undo-confirmation-and-shared-data) |

- `add` keeps every existing material slot and appends one. An object without materials then shows the new one,
  but **an object that already has materials looks the same** (its faces keep their slots). Each object in the
  result has `visible_change` and, when false, a note.
- `replace_slot` puts the material into slot `slot` (0 = first); other slots stay.
- `replace_all` leaves only this material, on every face (face material indices are reset to 0, so an old split
  cannot come back when slots are added later).

Materials no longer used by anything are listed in `now_unused` (Blender discards them when the file is saved and
reopened; Ctrl+Z brings them back). Refused: an unknown object (nothing is assigned), other object types, objects
in Edit Mode, mesh data shared with objects not in the list (without `allow_shared`).

---

## Cameras

### `create_camera`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | unused |
| `type` | string | `perspective` | `perspective`, `orthographic` |
| `lens_mm` | number | `50` | 1–5000; perspective only |
| `ortho_scale` | number | Blender's | > 0 (the width it sees, meters); orthographic only |
| `location` | [x, y, z] meters | `[0, 0, 0]` | |
| `rotation_deg` | [x, y, z] degrees | `[90, 0, 0]` (looks along +Y, like the front view) | |
| `collection` | string | the active collection | an existing collection |
| `make_scene_camera` | boolean | only when the scene has no camera | `true` makes it the scene camera; `false` never |

An existing scene camera is never replaced unless you ask (`previous_scene_camera` in the result says what was
replaced). Making it the scene camera is refused while timeline markers switch cameras. Usually call
`frame_camera` next.

### `set_camera`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | the scene camera | a camera object |
| `type` | string | unchanged | `perspective`, `orthographic` |
| `lens_mm` | number | unchanged | 1–5000; needs a perspective camera (change `type` in the same call) |
| `ortho_scale` | number | unchanged | > 0; needs an orthographic camera |
| `sensor_width_mm` | number | unchanged | 1–1000 |
| `clip_start`, `clip_end` | number | unchanged | > 0; start below end |
| `make_scene_camera` | boolean | `false` | `true` makes it the scene camera; `false` leaves that as it is |
| `allow_shared` | boolean | `false` | camera data shared with other cameras |

Refused: a non-camera object (the error lists the scene's cameras), keyframes or drivers on the settings being
changed. Run `frame_camera` again after changing the type or lens.

### `frame_camera`

Aims a camera at objects from a standard view and moves it until they fit, leaving a margin.

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `objects` | list of strings | required | 1–1000 geometry objects (the product, not the floor, cameras or lights) |
| `camera` | string | the scene camera | a camera object |
| `view` | string | `front` | see below |
| `margin` | number | `0.1` | 0–0.45: the share of the frame left free on each side |
| `lens_mm` | number | unchanged | 1–5000; set the lens in the same step (perspective) |
| `allow_shared` | boolean | `false` | camera data shared with other cameras |

| `view` | Camera position (from the objects' center) |
|---|---|
| `front` | at −Y, looking toward +Y |
| `side` | at +X (Blender's Right view) |
| `top` | above, looking down |
| `three_quarter` | 45° to the right of front, 25° up |
| `hero` | 35° to the right of front, 8° up: a low three-quarter product shot; pair it with `lens_mm` 85 |

Views use the world axes, not the objects' own rotation. Framing uses Blender's own `camera_fit_coords`, so the
render aspect ratio, sensor and camera type are respected; orthographic cameras get a new `ortho_scale`. The
objects' bounding box includes modifiers. A perspective camera always looks exactly in the view's direction, but
may sit slightly to the side of the line through the objects' center so that the whole box fits. The result warns
when the clipping range would cut the objects (`warnings`). Refused: no scene camera and none named, a non-camera,
non-geometry or empty objects, constraints or animation on the camera or its parents.

```json
{"objects": ["Bottle Body", "Bottle Neck", "Bottle Cap"], "camera": "Product Camera", "view": "hero", "lens_mm": 85, "margin": 0.12}
```

---

## Lights

### `create_light`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | unused |
| `type` | string | `point` | `point`, `sun`, `spot`, `area` |
| `power` | number | 10 W (sun: 1 W/m²), like Blender's Add menu | 0–10,000,000 |
| `color` | color | white | see [colors](#conventions) |
| `location` | [x, y, z] meters | `[0, 0, 0]` | |
| `rotation_deg` | [x, y, z] degrees | `[0, 0, 0]` (shining down) | not together with `target` |
| `target` | string | — | an object to point at (its geometry's center, or its origin for cameras, lights and empties) |
| `size` | number ≥ 0 | Blender's | radius for point and spot, edge length for area; **not** for sun |
| `shape` | string | `square` | area only: `square`, `rectangle`, `disk`, `ellipse` |
| `size_y` | number ≥ 0 | Blender's | area with `rectangle` or `ellipse` only |
| `spot_size_deg` | number | 45 | spot only: cone angle, 1–180 |
| `spot_blend` | number | 0.15 | spot only: edge softness, 0–1 |
| `angle_deg` | number | Blender's | sun only: apparent size, 0–180 (softens shadows) |
| `collection` | string | the active collection | an existing collection |

Lights shine along their −Z axis. A setting that does not fit the type is refused, not ignored. Example:

```json
{"name": "Accent", "type": "spot", "location": [0.12, -0.18, 0.2], "target": "Bottle Cap", "power": 2, "spot_size_deg": 25}
```

If a light uses Blender's color temperature option, the result shows `temperature_k` (Blender multiplies it with
the color).

### `update_light`

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `name` | string | required | a light object |
| `power`, `color`, `size`, `shape`, `size_y`, `spot_size_deg`, `spot_blend`, `angle_deg` | as above | unchanged | must fit the light's current type |
| `rotation_deg` or `target` | as above | unchanged | not both |
| `allow_shared` | boolean | `false` | light data shared with other lights |

Give at least one setting. Move a light with `transform_object`. The light's type cannot be changed. Refused:
settings for another type, shared data without `allow_shared`, keyframes or drivers on those settings,
constraints or animation that would undo a new direction.

### `create_three_point_lighting`

Adds three soft area lights for a product shot, placed relative to the camera.

| Parameter | Type | Default | Accepted |
|---|---|---|---|
| `objects` | list of strings | required | the product's geometry objects (not the floor or backdrop) |
| `camera` | string | the scene camera; without one, the front view | a camera object |
| `key_side` | string | `left` | `left` or `right`, seen from the camera |
| `intensity` | number | `1` | 0.01–100, multiplies all three |
| `name_prefix` | string | `""` | the lights are named prefix + `Key Light`, `Fill Light`, `Rim Light` (must be unused) |
| `collection` | string | the active collection | an existing collection |

| Light | Shape | Direction (from the camera's side of the product) | Light reaching the product |
|---|---|---|---|
| Key | square softbox | 55° toward `key_side`, 35° up | E |
| Fill | larger square softbox | 50° to the other side, 15° up | E / 4 |
| Rim | tall rectangular strip | behind, on the side opposite the key, 40° up | 1.5 E |

Distances and sizes are multiples of the product's size, and each light's power is E·π·d² (E = 4 × `intensity`,
d = its distance), so the exposure is the same for a ring and a sofa (checked by rendering the same scene at
20 cm and 2 m: identical brightness). The lights are hidden from camera rays but appear in reflections. Existing
lights stay on; the result's `warnings` lists them. The balance was calibrated with Blender's default dark-grey
world; another world or an HDRI changes it. Measurements:
[`tools/calibrate_three_point.py`](../tools/calibrate_three_point.py).

---

## Wire protocol (for other clients)

The add-on does not depend on MCP. Any program on the same computer that has the shared password can send one JSON
object per line to `127.0.0.1:9880` (protocol 2):

```
→ {"id": 1, "cmd": "scene.inspect", "params": {"limit": 5}, "token": "<shared password>"}
← {"id": 1, "ok": true, "result": {...}}
← {"id": 1, "ok": false, "error": {"type": "CommandError", "message": "...", "traceback": "...optional"}}
```

A line that is not a valid request, or carries a missing or wrong `token`, gets one error reply and the connection
is closed. Lines are limited to 1 MiB. The password and where it is stored: [SECURITY.md](../SECURITY.md).

Command names: `ping`, `scene.inspect`, `object.create`, `object.transform`, `object.apply_transform`,
`object.get`, `object.select`, `object.rename`, `object.duplicate`, `object.delete`, `collection.create`,
`collection.rename`, `collection.move_objects`, `material.create`, `material.update`, `material.assign`,
`camera.create`, `camera.set`, `camera.frame`, `light.create`, `light.update`, `light.three_point`, plus
`request.status` and `request.cancel` for confirmation requests. There is intentionally **no** command that
confirms a request: only the Confirm button's operator inside Blender does.

`protocol` in the `ping` result is raised whenever this format changes incompatibly (protocol 1, in unreleased
0.1.0, had no password).
