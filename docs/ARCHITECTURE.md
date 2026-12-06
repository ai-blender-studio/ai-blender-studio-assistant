# Architecture (Phase 2)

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
   │  JSON lines over TCP 127.0.0.1:9880 (BSA_PORT)
   ▼
addon/blender_studio_assistant/   Blender extension, stdlib only
   socket thread ──► queue ──► main thread (bpy.app.timers) ──► commands/*.py ──► bpy
```

Why a separate MCP process: the MCP SDK and its dependencies stay out of Blender's Python, and the server can be
tested without Blender. Why the main-thread queue: `bpy` is not thread-safe; the socket thread never touches `bpy`.

## Folder layout

Files marked *(planned)* do not exist yet; see the roadmap.

```
ai-blender-studio-assistant/
├─ addon/blender_studio_assistant/     the Blender extension
│  ├─ blender_manifest.toml  id, version (single source for the add-on), license, permissions
│  ├─ __init__.py        register, Port preference, Start/Stop operators, sidebar panel
│  ├─ server.py          socket thread + queue + pump(); pump() is callable directly by tests
│  ├─ protocol.py        {"id", "cmd", "params"} → {"id", "ok", "result" | "error"}
│  └─ commands/          plain functions: params dict in → JSON-safe dict out
│     ├─ __init__.py     registry, dispatch (param check, error → message/traceback), ping
│     ├─ base.py         CommandError, shared lookups
│     ├─ scene.py        inspect; statistics and report (planned)
│     ├─ objects.py      (planned) create, edit, delete, list
│     ├─ organize.py     (planned) collections, naming rules
│     ├─ materials.py    (planned) create Principled material, assign, list
│     ├─ camera_light.py (planned) camera rigs, light presets
│     ├─ render.py       (planned) settings, engine + device check, render still to a file
│     └─ scripts.py      (planned) validate scripts; run only if enabled in prefs
├─ mcp_server/
│  ├─ pyproject.toml     depends on mcp only; version must equal the add-on's
│  ├─ uv.lock            exact dependency versions (CI uses `uv sync --locked`)
│  └─ src/blender_studio_assistant_mcp/
│     ├─ server.py       one MCP tool per command, with annotations
│     └─ connection.py   TCP client, timeouts, readable errors
├─ tests/
│  ├─ run_blender_tests.py  builds + installs the add-on into a temp user folder, then runs blender/
│  ├─ blender/           inside real Blender: --background --factory-startup, temp BLENDER_USER_RESOURCES
│  ├─ mcp/               in-memory MCP client against a fake add-on socket
│  ├─ e2e/               MCP client → stdio MCP server → real throwaway Blender (needs BLENDER_BIN)
│  └─ tools/             tests for tools/check_repo.py
├─ tools/
│  ├─ check_repo.py      versions match, LICENSE copies match; with a tag: tag and CHANGELOG match too
│  ├─ build_release.py   reproducible extension zip + wheel + sdist + SHA256SUMS
│  └─ ci/install_blender.sh  checksum-verified official Blender download for CI
├─ .github/              CI and release workflows, issue and PR templates, Dependabot
└─ docs/                 ARCHITECTURE, INSTALL, TOOLS, RELEASING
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
| Arbitrary code | None today. Planned for M4 (`scripts.py`): off by default behind an add-on preference | Typed tools first; raw code is the other projects' job. |
| Bad request line | One error reply, then the connection is closed | A web page POSTing to 127.0.0.1 sends HTTP headers first, so it can never reach a command hidden in the body. |
| Safety hints | `read_only_hint` / `destructive_hint` on every tool | Clients can ask for approval on destructive tools. |
| Materials | Use the node tree new materials come with; never set deprecated `use_nodes`; handle `node_tree is None` | `use_nodes` is deprecated in 5.x, removal planned for 6.0. |
| Rendering | Check engine + device first; Cycles CPU fallback | EEVEE crashed the process on a no-GPU machine. |

## Roadmap

| Milestone | Content | Done when |
|---|---|---|
| M0 ✅ | Skeleton, protocol, dispatcher, `ping`, `scene.inspect`, MCP server with both tools | Done 2026-12-06: 21 add-on tests (incl. installed package) on 5.0/5.1/5.3, 5 MCP tests, 1 end-to-end test on 5.3. **Still untested: the GUI path** (timer firing, sidebar panel, `bpy.context.scene` inside a timer callback) |
| M1 | Objects + organize | Tests pass |
| M2 | Materials, camera and lights | Tests pass |
| M3 | Render settings + render with engine/device check | A real render file produced in a test |
| M4 | Script validate/run, error reporting, statistics report | Tests pass |
| Infra ✅ | LICENSE, README and docs, CONTRIBUTING, SECURITY, Code of Conduct, CHANGELOG, CI, reproducible release build, issue/PR templates | Done 2026-12-06 locally; the workflows run for the first time once the repository is on GitHub |
| M5 | Optional shared token between MCP server and add-on; GUI test of the timer path; screenshots in the docs | Tests pass |
| M6 | First release 0.1.0 | Maintainer approval, then publish the draft release |

How to run the tests: [CONTRIBUTING.md](../CONTRIBUTING.md#running-the-tests).

## Project decisions (2026-12-06)

1. Standalone project, own add-on and server, port 9880. Independent of other Blender MCP projects' code and
   protocols.
2. License: GPL-3.0-or-later for the whole repository.
3. MCP SDK 2.x for the server, in its own virtual environment.
4. Tests run only in a separate, throwaway Blender (`--background --factory-startup`, temporary
   `BLENDER_USER_RESOURCES`, free ports). They never connect to a running Blender or open anyone's .blend files.
5. One version number for add-on and server; `tools/check_repo.py` enforces it in CI and on release.
