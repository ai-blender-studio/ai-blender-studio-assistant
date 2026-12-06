# Tool reference

Each MCP tool forwards to one add-on command. Every tool carries MCP annotations, so clients can tell
read-only tools from ones that change the scene.

## `ping`

Read-only. Checks the connection and reports versions. Include its output in bug reports.

No parameters.

```json
{"pong": true, "protocol": 1, "addon_version": "0.1.0", "blender_version": "5.3.0",
 "background": false, "mcp_server_version": "0.1.0"}
```

`background` is true when Blender runs without a UI (`blender --background`).

## `inspect_scene`

Read-only. An overview of one scene.

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `scene` | string or null | current scene | Name of the scene to inspect. |
| `include_objects` | boolean | `true` | Include per-object summaries. |
| `limit` | integer ≥ 0 | `200` | Maximum number of object summaries. |

Result for Blender's default startup scene, shortened:

```json
{
  "scene": "Scene",
  "file": null,
  "unsaved_changes": false,
  "frame": {"start": 1, "end": 250, "current": 1, "fps": 24},
  "units": {"system": "METRIC", "length_unit": "METERS", "scale_length": 1.0},
  "render_engine": "BLENDER_EEVEE",
  "camera": "Camera",
  "object_count": 3,
  "objects_by_type": {"MESH": 1, "LIGHT": 1, "CAMERA": 1},
  "collections": {"name": "Scene Collection", "objects": 0,
                  "children": [{"name": "Collection", "objects": 3, "children": []}]},
  "objects": [
    {"name": "Cube", "type": "MESH", "data": "Cube", "parent": null, "collections": ["Collection"],
     "location": [0.0, 0.0, 0.0], "rotation_euler": [0.0, 0.0, 0.0], "rotation_mode": "XYZ",
     "scale": [1.0, 1.0, 1.0], "dimensions": [2.0, 2.0, 2.0], "materials": ["Material"],
     "hide_viewport": false, "hide_render": false}
  ],
  "objects_truncated": false
}
```

Errors: an unknown `scene` or a negative `limit` returns a `CommandError` naming the problem.

## Errors in general

- **`CommandError: ...`** means the request was understood but a value was wrong. The message says how to fix it.
- **Any other error type** is a bug in the add-on. It includes a Python traceback; please report it.
- **`Blender is not listening ...` / `did not answer ...`** are connection problems. See
  [INSTALL.md](INSTALL.md#troubleshooting).

## Wire protocol (for other clients)

The add-on does not depend on MCP. Any program can send one JSON object per line to `127.0.0.1:9880`:

```
→ {"id": 1, "cmd": "scene.inspect", "params": {"limit": 5}}
← {"id": 1, "ok": true, "result": {...}}
← {"id": 1, "ok": false, "error": {"type": "CommandError", "message": "...", "traceback": "...optional"}}
```

Add-on command names: `ping`, `scene.inspect`. A line that is not a valid request gets one error reply, and then
the connection is closed. `protocol` in the `ping` result is raised whenever this format changes incompatibly.
