# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and versions follow [Semantic Versioning](https://semver.org/). Before 1.0.0, minor versions may contain
breaking changes. The add-on and the MCP server always share one version number.

## [Unreleased]

## [0.2.0] - 2026-12-06

The first release. (0.1.0 was an internal milestone and was never released.)

### Added

- **22 MCP tools** for building and staging product scenes, each backed by a typed, validated command in the
  add-on ([docs/TOOLS.md](docs/TOOLS.md)):
  - connection and inspection: `ping`, `inspect_scene`, `get_object`;
  - objects: `create_objects` (cube, UV sphere, cylinder, cone, plane at exact sizes), `transform_object`,
    `apply_transform`, `select_objects`, `rename_object`, `duplicate_object`, `delete_objects`;
  - organizing: `create_collection`, `rename_collection`, `move_to_collection`;
  - materials (Principled BSDF; colors as sRGB hex or RGB): `create_material`, `update_material`,
    `assign_material`;
  - cameras: `create_camera`, `set_camera`, `frame_camera` (front, side, top, three-quarter and hero views,
    fitted with Blender's own framing);
  - lights: `create_light`, `update_light` (point, sun, spot, area), `create_three_point_lighting` (key, fill and
    rim area lights relative to the camera, with power that keeps the same exposure at any product size).
- **One undo step per change** for every tool that changes the scene.
- **Confirmation in Blender** for `apply_transform` and `delete_objects`: a popup and the Studio Assistant sidebar
  show a preview with Confirm and Cancel; the tool waits (45 s by default) and returns `executed`, `cancelled`,
  `not_confirmed` or `failed`. No command over the connection can confirm.
- **Shared-data protection**: changes that would also alter other objects need `allow_shared: true`, and results
  list what changed.
- **Shared password** between the MCP server and the add-on (256 random bits, per-user file, constant-time check,
  Regenerate button in the add-on preferences).
- Blender add-on (Blender 5.0+): local server on 127.0.0.1:9880 (Port preference), started and stopped from the
  Studio Assistant sidebar tab, commands run on Blender's main thread.
- MCP server (Python 3.11+, official MCP SDK 2.x), with read-only and destructive annotations on every tool.
- Documentation: README, installation guide, tool reference, security model, architecture, a reproducible
  perfume-bottle demonstration, and genuine visuals made by `tools/docs_visuals.py`.
- Tests:
  - add-on suite in a throwaway Blender (145 tests);
  - GUI test in a real Blender window: every scene-changing tool and Ctrl+Z, a 17-step workflow undone and redone,
    and `apply_transform` and `delete_objects` on an object in Edit Mode;
  - MCP server tests;
  - end-to-end tests through the real MCP connection, including the perfume-bottle workflow that uses all 22 tools;
  - each run on Blender 5.0, 5.1 and 5.3, with Cycles and EEVEE renders of the result.
- `tools/calibrate_three_point.py`, the render that set the three-point lighting values.
- CI on GitHub Actions (add-on and GUI tests on three Blender versions, MCP server on Linux, Windows and macOS with
  Python 3.11–3.13), reproducible release build with SHA256SUMS, issue and pull request templates.

### Security

- Every request must carry the shared password (protocol 2). Requests without it, and any line that is not a
  valid request, get one error reply and the connection is closed, which also stops web pages from reaching the
  add-on.
- `apply_transform` and `delete_objects` are refused while known add-ons that run arbitrary Python for AI clients
  (ahujasid's Blender MCP, Blender Lab MCP) are enabled in the same Blender, because they could press Confirm. This
  is a policy check, not a security boundary; see [SECURITY.md](SECURITY.md).

### Known limitations

- "Glass" materials use alpha only (no transmission or index of refraction); EEVEE dithers them.
- `get_object` lists material names but not their values.
- No rendering tool yet; no depth of field, light temperature or light type change.
- Only `apply_transform` and `assign_material` check the object's mode; the other tools are designed for Object
  Mode and do not check it.
- The add-on is tested on Windows and Linux, not on macOS.
- Three-point lighting was calibrated with Blender's default world; another world or an HDRI changes the balance.
