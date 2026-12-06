# Releasing (maintainers)

## One-time repository setup

- **Settings › Code security › Private vulnerability reporting: enable.** SECURITY.md sends reporters there.
- **Settings › General › Features:** keep Issues on; the issue templates disable blank issues.
- **Settings › Branches:** protect `main` and require the CI checks to pass before merging.
- Fill in the contact in `CODE_OF_CONDUCT.md`.

The add-on and the MCP server are released together under one version, `MAJOR.MINOR.PATCH`
([SemVer](https://semver.org/); before 1.0.0 a minor version may break things).

## Steps

1. Set the same version in `addon/blender_studio_assistant/blender_manifest.toml` and `mcp_server/pyproject.toml`,
   then run `uv lock` in `mcp_server/`.
2. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` and add a new empty
   `## [Unreleased]` above it.
3. Check: `python tools/check_repo.py vX.Y.Z` must print `OK`.
4. Commit and push. CI must pass.
5. On GitHub: **Actions › Release › Run workflow**, choosing the branch to release. The workflow checks that the
   version is consistent and not released yet, runs every test suite (add-on, GUI, MCP server, end-to-end with
   Cycles and EEVEE), builds the artifacts and creates a **draft** release `vX.Y.Z` targeting that exact commit,
   with the CHANGELOG section as notes:
   - `blender_studio_assistant-X.Y.Z.zip`, the Blender extension,
   - `blender_studio_assistant_mcp-X.Y.Z-py3-none-any.whl` and `.tar.gz`, the MCP server,
   - `SHA256SUMS`.

   No tag is pushed. GitHub creates the tag when the draft is published, on the commit the draft targets.
   (GitHub shows **Run workflow** only when `release.yml` is on the default branch.)
6. Install the files the way users get them and use them: `tools/smoke_test_release.py` installs the zip into an
   empty Blender profile and the wheel into an empty virtual environment, then calls the tools through the
   installed MCP server (run it with the project's environment, which has the MCP client):

   ```sh
   mcp_server/.venv/bin/python tools/smoke_test_release.py --dist dist /path/to/blender-5.0 /path/to/blender-5.3
   ```

7. Verify the build is reproducible (below), read the draft, then publish it. Releases are immutable once
   published: the files and the tag can no longer change.

The draft for v0.2.0 was made before this workflow was on the default branch: its files were built locally with
the same toolchain (`tools/build_release.py`, Blender 5.3.0, uv 0.11.33), checked, and attached by hand.

## Reproducible builds

`tools/build_release.py` is designed to produce byte-identical artifacts from the same source with the same
toolchain: the Blender version that runs `extension build` and the uv version that builds the wheel. Both are
pinned in `.github/workflows/release.yml` (`BUILD_BLENDER`, `BUILD_UV`). The extension zip is rewritten with
sorted, uncompressed entries and fixed timestamps, uv gets a fixed `SOURCE_DATE_EPOCH`, and `.gitattributes`
forces LF line endings so checkouts on every OS contain the same bytes.

Verified so far: repeated builds on one machine are byte-identical, even after every source file's modification
time changes. Not yet verified: that a local build matches the CI build. Compare the two SHA256SUMS after the
first release-workflow run.

To verify a release, check out the tag, install the same Blender and uv versions, and run:

```sh
python tools/build_release.py --blender /path/to/blender --out /tmp/verify
diff /tmp/verify/SHA256SUMS SHA256SUMS   # the file attached to the release
```

## Not automated yet

Publishing the MCP server to PyPI, and submitting the add-on to extensions.blender.org. Both need maintainer
accounts and are decided separately.
