# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and versions follow [Semantic Versioning](https://semver.org/). Before 1.0.0, minor versions may contain
breaking changes. The add-on and the MCP server always share one version number.

## [Unreleased]

### Added

- Blender add-on (Blender 5.0+): local server on 127.0.0.1:9880 that runs commands on Blender's main thread,
  with a Studio Assistant sidebar tab (Start/Stop) and a Port preference.
- Commands `ping` and `scene.inspect`.
- MCP server (Python 3.11+, MCP SDK 2.x) with the tools `ping` and `inspect_scene`, both marked read-only.
- Tests: add-on suite in a throwaway Blender (5.0, 5.1, 5.3), MCP server tests, an end-to-end test.
- CI on GitHub Actions, reproducible release build with SHA256SUMS, issue and pull request templates.

### Security

- Any invalid request line closes the connection, so a web page cannot smuggle a command to the add-on.
