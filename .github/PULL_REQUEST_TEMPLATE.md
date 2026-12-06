## What and why

<!-- What does this change, and which issue does it address? "Fixes #123" closes the issue on merge. -->

## How it was tested

<!-- The commands you ran and the Blender version(s) you ran them on. -->

- [ ] `python tests/run_blender_tests.py <path to blender>`
- [ ] `uv run python -m unittest discover -s ../tests/mcp -v` (in `mcp_server/`)
- [ ] `python tools/check_repo.py`

## Checklist

- [ ] New or changed commands have tests in `tests/blender/` (and `tests/mcp/` if the MCP tool changed).
- [ ] `docs/TOOLS.md` and `CHANGELOG.md` (under "Unreleased") are updated.
- [ ] The add-on still has no third-party dependencies.
- [ ] I wrote this code or have the right to contribute it under GPL-3.0-or-later.
