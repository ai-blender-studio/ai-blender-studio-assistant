# AI Blender Studio Assistant

[![CI](https://github.com/ai-blender-studio/ai-blender-studio-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/ai-blender-studio/ai-blender-studio-assistant/actions/workflows/ci.yml)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

Typed, reviewable [MCP](https://modelcontextprotocol.io) tools that let an AI assistant handle repetitive
Blender studio work: inspecting scenes today, and organizing, materials, cameras and lights, rendering and
reports as the project grows.

> **Status: early development (0.1.0, not yet released).** Two tools exist so far: `ping` and
> `inspect_scene`. Everything below describes what works now. The [roadmap](docs/ARCHITECTURE.md#roadmap)
> lists what is planned.

## Why another Blender MCP project?

Existing Blender MCP integrations mostly give the AI a "run this Python" tool plus a few scene readers. That is
powerful but hard to review: every request turns into new, unchecked `bpy` code.

This project takes the other route. Each tool is a small, tested Blender command with typed inputs, a clear
result and an honest read-only or destructive label, so an MCP client can ask you before anything changes.
It runs on its own port (9880) and can be used next to other Blender MCP add-ons.

## How it works

```
AI client (Claude Code, Claude Desktop, any MCP client)
   │  MCP over stdio
   ▼
MCP server  (mcp_server/, Python 3.11+, separate process)
   │  one JSON line per request, TCP 127.0.0.1:9880
   ▼
Blender add-on  (addon/blender_studio_assistant/, no third-party dependencies)
   socket thread → queue → Blender's main thread → bpy
```

The MCP server never imports `bpy`, and the add-on never touches `bpy` outside Blender's main thread. Details are
in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tools

| Tool | Changes the scene? | What it does |
|---|---|---|
| `ping` | No | Checks the connection; returns Blender, add-on, protocol and MCP server versions. |
| `inspect_scene` | No | Frame range, units, render engine, camera, collection tree, object counts and per-object summaries. |

Full parameters and example output: [docs/TOOLS.md](docs/TOOLS.md).

## Requirements

- Blender **5.0 or newer**. The test suite runs on 5.0.0, 5.1.1 and 5.3.0.
- Python **3.11 or newer** and [uv](https://docs.astral.sh/uv/) for the MCP server.
- An MCP client, for example Claude Code or Claude Desktop.

## Quick start (from source)

1. **Build and install the add-on.** In the repository folder (if `blender` is not on your PATH, use the full
   path to the Blender executable):

   ```sh
   mkdir dist
   blender --command extension build --source-dir addon/blender_studio_assistant --output-dir dist
   blender --command extension install-file -r user_default -e dist/blender_studio_assistant-0.1.0.zip
   ```

2. **Start the add-on's server.** In Blender, open the 3D Viewport sidebar (`N`), select the
   **Studio Assistant** tab and press **Start Server**.

3. **Register the MCP server with your client.** For Claude Code:

   ```sh
   claude mcp add blender-studio -- uv --directory /path/to/ai-blender-studio-assistant/mcp_server run blender-studio-assistant-mcp
   ```

   Then ask the assistant to "ping Blender" or "inspect the current scene".

Other clients, ports and troubleshooting: [docs/INSTALL.md](docs/INSTALL.md).

## Security

The add-on listens on 127.0.0.1 only and has no command that runs arbitrary code. Any program on your
computer can connect to it, the same as with other Blender MCP add-ons. Read [SECURITY.md](SECURITY.md) before
using it on a shared machine, and use it to report vulnerabilities.

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md), which covers the development setup,
the tests and how to add a new tool. Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).
Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).

Maintained by AI Blender Studio.

This is an independent project. It is not affiliated with or endorsed by the Blender Foundation or Anthropic.
Blender is a trademark of the Blender Foundation.
