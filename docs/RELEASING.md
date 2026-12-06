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
4. Commit, then tag and push the tag:

   ```sh
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```

5. The **Release** workflow checks the tag, runs every test suite, builds the artifacts and creates a **draft**
   GitHub release with the CHANGELOG section as notes:
   - `blender_studio_assistant-X.Y.Z.zip`, the Blender extension,
   - `blender_studio_assistant_mcp-X.Y.Z-py3-none-any.whl` and `.tar.gz`, the MCP server,
   - `SHA256SUMS`.
6. Verify the build is reproducible (below), read the draft, then publish it.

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
