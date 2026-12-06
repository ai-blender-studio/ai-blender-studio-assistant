# AI Blender Studio Assistant

[![CI](https://github.com/ai-blender-studio/ai-blender-studio-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/ai-blender-studio/ai-blender-studio-assistant/actions/workflows/ci.yml)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

A Blender add-on and an [MCP](https://modelcontextprotocol.io) server that give an AI assistant, such as Claude
Code, **22 typed tools for building and staging product scenes in Blender**: create and arrange objects at exact
sizes, organize them into collections, create and assign materials, set up and frame cameras, and light the
product, with every change undoable and the destructive ones waiting for your click in Blender.

![A perfume bottle built and lit through AI Blender Studio Assistant's MCP tools, rendered in Cycles](docs/images/perfume-bottle.jpg)

*Every object, material, camera and light in this scene was created through MCP tool calls by the project's
end-to-end test ([how it is made](docs/DEMO_PERFUME_BOTTLE.md)); only the render settings were raised for this
picture (Cycles, 128 samples, denoised).*

> **Status: v0.2.0, the first release.** Before 1.0, minor versions may change things. The tools are tested end to
> end on Blender 5.0, 5.1 and 5.3. The tests call them in a scripted order; how well an AI uses them depends on the
> model and your instructions.

## What it does, and what it does not

- **Typed tools, not code.** Each tool is a small, tested Blender command with checked inputs and a clear result.
  There is no tool that runs arbitrary Python, so every change is one you can read in the tool call.
- **Exact and predictable.** Sizes in meters, angles in degrees, colors as hex or RGB. New names must be unused
  (no silent `.001`), and a call that cannot be completed changes nothing at all.
- **Undo for everything.** Each change adds exactly one undo step: Ctrl+Z in Blender takes it back.
- **You stay in control of destructive steps.** Deleting objects and applying transforms only happen after you
  click **Confirm** inside Blender. The AI client has no way to confirm for you.
- **Shared data is protected.** A change that would also alter other objects (a shared material, mesh, camera or
  light) is refused unless the client explicitly asks for it, and the result lists what changed.
- **Runs next to other Blender MCP add-ons** on its own port (9880), with its own shared password.

It does **not** model freeform shapes, sculpt, texture, animate or render yet; see the [roadmap](#roadmap).

## Tools

| Area | Tools |
|---|---|
| Connection and inspection | `ping`, `inspect_scene`, `get_object` |
| Objects | `create_objects` (cube, UV sphere, cylinder, cone, plane at exact sizes), `transform_object`, `apply_transform` ✋, `select_objects`, `rename_object`, `duplicate_object`, `delete_objects` ✋ |
| Organizing | `create_collection`, `rename_collection`, `move_to_collection` |
| Materials (Principled BSDF) | `create_material`, `update_material`, `assign_material` |
| Cameras | `create_camera`, `set_camera`, `frame_camera` (front, side, top, three-quarter and hero views) |
| Lights | `create_light`, `update_light` (point, sun, spot, area), `create_three_point_lighting` |

✋ waits for you to click Confirm in Blender. Every parameter, default and result:
**[docs/TOOLS.md](docs/TOOLS.md)**.

## How it works

```
AI client (Claude Code, Claude Desktop, any MCP client)
   │  MCP over stdio
   ▼
MCP server        mcp_server/, a separate process (Python 3.11+, official MCP SDK), no Blender code
   │  one JSON line per request with the shared password, TCP 127.0.0.1:9880
   ▼
Blender add-on    addon/blender_studio_assistant/, standard library only
   socket thread → queue → Blender's main thread → typed commands → bpy
```

The MCP server describes each tool to the AI (with read-only and destructive hints) and checks the inputs; the
add-on checks them again and does the work on Blender's main thread, one command at a time. Details and design
decisions: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![The Studio Assistant tab in Blender's sidebar, with a delete request waiting for Confirm](docs/images/studio-assistant-panel.png)

*The add-on in Blender: the Studio Assistant sidebar tab with the server running, and a delete request from the AI
waiting for a person to Confirm (popup on the left, sidebar on the right). Screenshot of a real Blender 5.3 window,
made with [`tools/docs_visuals.py`](tools/docs_visuals.py).*

## Supported versions

| Part | Supported | Tested |
|---|---|---|
| Blender add-on | Blender **5.0 or newer** | 5.0.0, 5.1.1 and 5.3.0, on Windows and Linux (other 5.x versions and macOS are not tested) |
| MCP server | Python **3.11 or newer** | 3.11, 3.12 and 3.13 on Linux, Windows and macOS |
| MCP client | any client that starts stdio MCP servers | the automated tests use the official MCP Python SDK client; setup is documented for Claude Code and Claude Desktop |

## Get started

1. **Install the add-on**: download `blender_studio_assistant-0.2.0.zip` from the
   [Releases page](https://github.com/ai-blender-studio/ai-blender-studio-assistant/releases), then in Blender
   **Edit › Preferences › Get Extensions › ⌄ › Install from Disk…**.
2. **Start it**: 3D Viewport sidebar (**N**) › **Studio Assistant** › **Start Server**.
3. **Install the MCP server** with [uv](https://docs.astral.sh/uv/):
   `uv tool install blender_studio_assistant_mcp-0.2.0-py3-none-any.whl`.
4. **Connect Claude Code**: `claude mcp add blender-studio -- blender-studio-assistant-mcp`.
5. **Test**: ask Claude to "call the blender-studio ping tool".

Step-by-step instructions, Claude Desktop, settings and troubleshooting: **[docs/INSTALL.md](docs/INSTALL.md)**.

## Demonstration: a perfume bottle

[docs/DEMO_PERFUME_BOTTLE.md](docs/DEMO_PERFUME_BOTTLE.md) walks through a complete product scene built only
through the MCP tools: a perfume bottle's body, neck and cap at exact sizes, stacked, renamed and organized,
given glass, gold and black materials, framed by an 85 mm hero camera and lit with three-point lighting. Along
the way, 15 invalid calls (duplicate names, misspelled objects, wrong values) are each shown to change nothing.

It is an automated test you can rerun; it keeps the finished `.blend`, a Cycles and an EEVEE render, and a log
of every call:

```powershell
cd mcp_server
$env:BLENDER_BIN = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
$env:BSA_DEMO_OUT = "$HOME/perfume-demo"
uv run python -m unittest discover -s ../tests/e2e -p test_perfume_bottle.py -v
```

The test proves the tools build this scene when called in that order. It does not show that an AI model would
choose these calls by itself; the walkthrough also shows how to try it with Claude.

## Security

The add-on listens on 127.0.0.1 only, and only after you press Start Server. Every request must carry a shared
password generated on your computer (256 random bits, stored in a per-user file outside any project, never shown).
There is no command that runs arbitrary code, and no command over the connection can confirm a destructive request.

One honest limit: any Python running inside the same Blender (for example another add-on that executes code for
an AI) could press Confirm. Destructive tools are therefore refused while known code-running AI add-ons are
enabled, and the docs recommend a separate Blender profile for them. Read **[SECURITY.md](SECURITY.md)** for
exactly what is and is not protected, and to report a vulnerability.

## Roadmap

Implemented features are everything above. These are **planned, not implemented**:

- Rendering: render settings and rendering a still to a file, with an engine and device check.
- Reading material values in `get_object` (today it lists material names only).
- Glass: transmission and index of refraction, and EEVEE's blended transparency (today "glass" is alpha only, which
  EEVEE dithers).
- Camera depth of field; light color temperature; changing a light's type.
- Mode checks for every tool (today only `apply_transform` and `assign_material` check the object's mode).
- Publishing the MCP server on PyPI and the add-on on extensions.blender.org.

Ideas and requests are welcome in the [issues](https://github.com/ai-blender-studio/ai-blender-studio-assistant/issues).

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md): the development setup, the test suites
(add-on in a throwaway Blender, MCP server, end-to-end, GUI) and how to add a tool. Everyone taking part follows
the [Code of Conduct](CODE_OF_CONDUCT.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).

Maintained by AI Blender Studio.

This is an independent project. It is not affiliated with or endorsed by the Blender Foundation or Anthropic.
Blender is a trademark of the Blender Foundation.
