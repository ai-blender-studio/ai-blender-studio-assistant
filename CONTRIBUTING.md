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

# 2. GUI test: a real Blender window opens for about half a minute (on Linux CI it runs on a virtual display).
#    Every scene-changing tool runs through the timer path and is undone with Ctrl+Z; then a whole workflow is
#    undone and redone step by step.
python tests/run_gui_tests.py /path/to/blender

# 3. MCP server, no Blender needed
cd mcp_server
uv run python -m unittest discover -s ../tests/mcp -v

# 4. End to end: MCP client -> MCP server -> real throwaway Blender, including the perfume-bottle workflow
#    (all 22 tools) and Cycles and EEVEE renders of the result
BLENDER_BIN=/path/to/blender uv run python -m unittest discover -s ../tests/e2e -v

# 5. Repository checks (versions, license copies, no metadata in committed images)
cd ..
python tools/check_repo.py
python -m unittest discover -s tests/tools -v
```

On Windows PowerShell, set variables with `$env:BLENDER_BIN = "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"`.

No test touches your Blender, your preferences, your files or the real shared password: each starts its own
Blender with a temporary user folder, a temporary password file and a free port. A missing prerequisite is never a
silent pass: `REQUIRE_E2E=1` makes a missing `BLENDER_BIN` a failure, and `REQUIRE_EEVEE=1` does the same for an
EEVEE render that cannot run (CI sets both). `BSA_DEMO_OUT=<folder>` keeps the perfume bottle's `.blend`, renders
and call log ([docs/DEMO_PERFUME_BOTTLE.md](docs/DEMO_PERFUME_BOTTLE.md)).

CI runs all of these on every push and pull request: the add-on, GUI and end-to-end tests on Blender 5.0, 5.1 and
5.3, and the MCP server on Linux, Windows and macOS with Python 3.11 to 3.13.

## Adding a tool

A tool has four parts. `material.create` / `create_material` is a good example to copy.

1. **Command** in `addon/blender_studio_assistant/commands/<area>.py`: a plain function with keyword parameters
   that returns a JSON-safe `dict`. Validate inputs and raise `CommandError` with a helpful message for anything
   the caller can fix.
2. **Register** it in `COMMANDS` in `commands/__init__.py` under a dotted name such as `material.create`.
3. **MCP tool** in `mcp_server/src/blender_studio_assistant_mcp/server.py`: typed parameters, a docstring the AI
   will read, and annotations. Use `READ_ONLY` only if it truly changes nothing; otherwise set
   `destructive_hint` honestly.
4. **Tests and docs**: tests in `tests/blender/` (and `tests/mcp/` for the tool); if it changes the scene, a step
   in `tests/gui/gui_harness.py` that checks one Ctrl+Z takes it back; an entry in [docs/TOOLS.md](docs/TOOLS.md);
   and a line under "Unreleased" in [CHANGELOG.md](CHANGELOG.md).

Every command that changes the scene validates all inputs before changing anything, ends with exactly one undo
step (`push_undo`), refuses data linked from other files (`require_local`), and never renames silently. A command
that removes or rewrites data creates a confirmation request instead of acting (see `pending.py` and
`delete_objects`).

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
- Commit messages: a short imperative subject line ("Add material.create command"), then the why if it is not
  obvious.
- CI must pass. A maintainer reviews every pull request before merging.

## License of contributions

This project is licensed under GPL-3.0-or-later. By submitting a contribution you agree that it is licensed under
the same terms, and you confirm that you wrote it or otherwise have the right to submit it. There is no CLA.
