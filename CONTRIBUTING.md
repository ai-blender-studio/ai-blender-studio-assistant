# Contributing

Thanks for helping. Bug reports, tool ideas, documentation fixes and code are all welcome. For anything bigger
than a small fix, please open an issue first so we can agree on the approach before you spend time on it.

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Development setup

You need:

- Blender 5.0 or newer (any installed version; tests never touch your preferences or files),
- Python 3.11+ and [uv](https://docs.astral.sh/uv/),
- Git.

```sh
git clone <your fork>
cd ai-blender-studio-assistant/mcp_server
uv sync
```

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first: it explains how the add-on and the MCP server fit
together and why.

## Running the tests

```sh
# 1. Add-on, inside a throwaway Blender (factory settings, empty temporary user folder, random free ports)
python tests/run_blender_tests.py /path/to/blender

# 2. MCP server, no Blender needed
cd mcp_server
uv run python -m unittest discover -s ../tests/mcp -v

# 3. End to end: MCP client -> MCP server -> real throwaway Blender
BLENDER_BIN=/path/to/blender uv run python -m unittest discover -s ../tests/e2e -v

# 4. Repository checks (versions, license copies)
cd ..
python tools/check_repo.py
python -m unittest discover -s tests/tools -v
```

On Windows PowerShell, set the variable with `$env:BLENDER_BIN = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"`.

CI runs all of these on every pull request: the add-on on Blender 5.0, 5.1 and 5.3, and the MCP server on
Linux, Windows and macOS with Python 3.11 to 3.13.

## Adding a tool

A tool has four parts. `scene.inspect` / `inspect_scene` is the example to copy.

1. **Command** in `addon/blender_studio_assistant/commands/<area>.py`: a plain function with keyword parameters
   that returns a JSON-safe `dict`. Validate inputs and raise `CommandError` with a helpful message for anything
   the caller can fix.
2. **Register** it in `COMMANDS` in `commands/__init__.py` under a dotted name such as `objects.create`.
3. **MCP tool** in `mcp_server/src/blender_studio_assistant_mcp/server.py`: typed parameters, a docstring the AI
   will read, and annotations. Use `READ_ONLY` only if it truly changes nothing; otherwise set
   `destructive_hint` honestly.
4. **Tests and docs**: tests in `tests/blender/` (and `tests/mcp/` for the tool), an entry in
   [docs/TOOLS.md](docs/TOOLS.md), and a line under "Unreleased" in [CHANGELOG.md](CHANGELOG.md).

## Rules for add-on code

- **Standard library only.** Nothing may need installing into Blender's Python.
- **`bpy` only on the main thread.** Commands are run by `server.pump()`; socket threads never call `bpy`.
- **No hidden side effects.** A command never saves or opens .blend files, never changes preferences, and changes
  only what its name and parameters say.
- **Check the API you use** on the oldest supported Blender (5.0). Avoid deprecated API such as
  `Material.use_nodes`.
- **Tests use the factory startup scene** (Cube, Camera, Light) or build their own data, and clean up.

## Style

- Follow PEP 8 with lines up to 120 characters. Match the surrounding code.
- Comment the *why*, not the *what*.
- Every source file starts with `# SPDX-License-Identifier: GPL-3.0-or-later`.

## Pull requests

- Keep one change per pull request and describe how you tested it. The template has a checklist.
- Commit messages: a short imperative subject line ("Add objects.create command"), then the why if it is not
  obvious.
- CI must pass. A maintainer reviews every pull request before merging.

## License of contributions

This project is licensed under GPL-3.0-or-later. By submitting a contribution you agree that it is licensed under
the same terms, and you confirm that you wrote it or otherwise have the right to submit it. There is no CLA.
