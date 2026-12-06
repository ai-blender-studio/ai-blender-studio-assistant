# Architecture

## Positioning

Two Blender MCP projects already exist:

- **Blender Lab MCP** (official, GPL-3.0-or-later, Blender 5.1+): run Python, object/blend-file summaries,
  screenshots, thumbnails, API/manual docs search.
- **ahujasid/blender-mcp** (MIT): scene/object info, run Python, asset services (Poly Haven, Sketchfab, Hyper3D).

Both are mostly "run arbitrary code" plus a few readers. This project's job is different: **typed, high-level,
reviewable tools** for repetitive studio tasks (organize a scene, build a material, set up camera and lights,
configure and run a render, produce a report), so an AI client does not have to write raw `bpy` for each one.
It runs alongside the other two on its own port and never uses their wire protocols.

## Shape

```
AI client (Claude Code, Claude Desktop, ...)
   │  MCP over stdio
   ▼
mcp_server/   separate process, mcp SDK, no bpy
   │  JSON lines over TCP 127.0.0.1:9880 (BSA_PORT), each with the shared password (protocol 2)
   ▼
addon/blender_studio_assistant/   Blender extension, stdlib only
   socket thread ──► queue ──► main thread (bpy.app.timers) ──► commands/*.py ──► bpy
```

Why a separate MCP process: the MCP SDK and its dependencies stay out of Blender's Python, and the server can be
tested without Blender. Why the main-thread queue: `bpy` is not thread-safe; the socket thread never touches `bpy`.

## Folder layout

```
ai-blender-studio-assistant/
├─ addon/blender_studio_assistant/     the Blender extension (standard library only)
│  ├─ blender_manifest.toml  id, version (single source for the add-on), license, permissions
│  ├─ __init__.py        register, preferences (Port, password file, Regenerate), operators, sidebar panel
│  ├─ server.py          socket thread + queue + pump(); pump() is callable directly by tests
│  ├─ protocol.py        {"id", "cmd", "params", "token"} → {"id", "ok", "result" | "error"}
│  ├─ auth.py            shared password: generate, store per user, compare in constant time
│  ├─ pending.py         requests a person confirms in Blender; the code-running add-on check
│  └─ commands/          plain functions: params dict in → JSON-safe dict out
│     ├─ __init__.py     registry, dispatch (param check, error → message/traceback), ping
│     ├─ base.py         CommandError, validation, lookups, colors, framing and aiming helpers
│     ├─ scene.py        inspect_scene, object summaries
│     ├─ objects.py      create, transform, apply transform, get, select
│     ├─ manage.py       rename, duplicate, delete
│     ├─ organize.py     collections
│     ├─ materials.py    Principled BSDF materials
│     ├─ cameras.py      create, set, frame
│     ├─ lights.py       create, update, three-point lighting
│     └─ requests.py     status and cancel of confirmation requests (there is no confirm command)
├─ mcp_server/
│  ├─ pyproject.toml     depends on mcp only; version must equal the add-on's
│  ├─ uv.lock            exact dependency versions (CI uses `uv sync --locked`)
│  └─ src/blender_studio_assistant_mcp/
│     ├─ server.py       one MCP tool per command, with annotations and the confirmation wait
│     └─ connection.py   TCP client, password file, timeouts, readable errors
├─ tests/
│  ├─ run_blender_tests.py  builds + installs the add-on into a temp user folder, then runs blender/
│  ├─ blender/           inside real Blender: --background --factory-startup, temp BLENDER_USER_RESOURCES
│  ├─ run_gui_tests.py, gui/  a real Blender window: the timer path, Ctrl+Z for every tool, an undo/redo walk
│  ├─ mcp/               in-memory MCP client against a fake add-on socket
│  ├─ e2e/               MCP client → stdio MCP server → real throwaway Blender; the perfume-bottle workflow,
│  │                     an independent check of the saved scene and Cycles/EEVEE renders
│  └─ tools/             tests for tools/check_repo.py and tools/image_metadata.py
├─ tools/
│  ├─ check_repo.py      versions match, LICENSE copies match, images carry no metadata; with a tag: tag and
│  │                     CHANGELOG match too
│  ├─ build_release.py   reproducible extension zip + wheel + sdist + SHA256SUMS
│  ├─ calibrate_three_point.py  the render that set the three-point lighting values
│  ├─ docs_visuals.py    the images in docs/images, without metadata
│  ├─ image_metadata.py  finds and strips image metadata (Blender writes the .blend's full path into renders)
│  └─ ci/install_blender.sh  checksum-verified official Blender download for CI
├─ .github/              CI and release workflows, issue and PR templates, Dependabot
└─ docs/                 ARCHITECTURE, INSTALL, TOOLS, DEMO_PERFUME_BOTTLE, RELEASING, images/
```

## Decisions

| Decision | Choice | Reason |
|---|---|---|
| Test runtime | The installed Blender binaries (5.0, 5.1, 5.3), not PyPI `bpy` | No download; tests what users actually run; gives a version matrix. |
| Minimum Blender | Lowest version that passes the test suite: 5.0.0 (M0 passes on 5.0.0, 5.1.1, 5.3.0) | Not assumed. |
| Main-thread pump | UI: `bpy.app.timers` calls `pump()` every 0.05 s. Tests and headless use call `pump()` themselves | Verified on 5.3: timers never fire in `blender --background --python`, Blender exits when the script ends. |
| Add-on dependencies | None (stdlib only) | Nothing installed into Blender's Python. |
| Port | 9880, `BSA_PORT` override, 127.0.0.1 only | 9876/9877/9400 are taken by other add-ons. |
| Names | package `blender_studio_assistant`, MCP name `blender-studio`, prop prefix `bsa_` | `blender-mcp` and `mcp` are already used twice. |
| Arbitrary code | None | Typed tools only; raw code is the other projects' job. |
| Bad request line | One error reply, then the connection is closed | A web page POSTing to 127.0.0.1 sends HTTP headers first, so it can never reach a command hidden in the body. |
| Authentication | Shared password in a per-user file, read by the MCP server on every request (protocol 2) | Other local programs without the file cannot send commands; regenerating takes effect at once. |
| Destructive changes | `apply_transform`, `delete_objects` create a request; only the Confirm operator in Blender runs it; refused while known code-running AI add-ons are enabled | An AI client must not be able to approve its own destructive change. Honest limit: any Python inside the same Blender can call the operator (SECURITY.md). |
| Undo | Every change ends with one `ed.undo_push` | Verified in a real window for every tool (GUI test). |
| Safety hints | `read_only_hint` / `destructive_hint` on every tool | Clients can ask for approval on destructive tools. |
| Materials | Use the node tree new materials come with; never set deprecated `use_nodes`; handle `node_tree is None` | `use_nodes` is deprecated in 5.x, removal planned for 6.0. |
| Rendering (planned tool) | Check engine + device first | EEVEE needs OpenGL; in CI it renders through Mesa's software OpenGL on a virtual display. |

## Roadmap

| Milestone | Content | State |
|---|---|---|
| M0 | Skeleton, protocol, dispatcher, `ping`, `inspect_scene` | Done |
| M1 | Objects and organizing | Done (v0.2.0) |
| M2 | Materials, cameras and lights | Done (v0.2.0) |
| M5 | Shared password, GUI test of the timer path, screenshots in the docs | Done (v0.2.0) |
| M6 | First release | v0.2.0 prepared; published by a maintainer |
| M3 | Render settings and rendering a still, with an engine and device check | Planned |
| — | Material values in `get_object`, glass with transmission, depth of field, light temperature | Planned |
| M4 | Statistics and scene reports | Planned |

How to run the tests: [CONTRIBUTING.md](../CONTRIBUTING.md#running-the-tests).

## Project decisions (2026-12-06)

1. Standalone project, own add-on and server, port 9880. Independent of other Blender MCP projects' code and
   protocols.
2. License: GPL-3.0-or-later for the whole repository.
3. MCP SDK 2.x for the server, in its own virtual environment.
4. Tests run only in a separate, throwaway Blender (`--background --factory-startup`, temporary
   `BLENDER_USER_RESOURCES`, free ports). They never connect to a running Blender or open anyone's .blend files.
5. One version number for add-on and server; `tools/check_repo.py` enforces it in CI and on release.
