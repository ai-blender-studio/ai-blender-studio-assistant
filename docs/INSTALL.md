# Installation and setup

AI Blender Studio Assistant has two parts that work together:

1. the **Blender add-on**, which runs inside Blender and does the actual work, and
2. the **MCP server**, a small program your AI client (for example Claude Code) starts, which passes the AI's tool
   calls to the add-on.

You need both. This guide takes about ten minutes.

## What you need

- **Blender 5.0 or newer.** Tested on 5.0.0, 5.1.1 and 5.3.0 (Windows and Linux). Other 5.x versions are not tested.
- **uv**, which installs and runs the MCP server (and the right Python for it). Install it once from
  [docs.astral.sh/uv](https://docs.astral.sh/uv/getting-started/installation/).
- An **MCP client**: Claude Code (below), Claude Desktop, or any client that can start a stdio MCP server.

In the commands below, `blender` means your Blender program. If typing `blender` does not work, use its full path,
for example `"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"` on Windows (in PowerShell, put `&`
before it) or `/Applications/Blender.app/Contents/MacOS/Blender` on macOS.

## Step 1: Install the Blender add-on

1. Download `blender_studio_assistant-0.2.0.zip` and `SHA256SUMS` from the
   [Releases page](https://github.com/ai-blender-studio/ai-blender-studio-assistant/releases).
2. Optional but recommended: check the download. The number printed must match the line for the zip in
   `SHA256SUMS`.

   ```powershell
   Get-FileHash blender_studio_assistant-0.2.0.zip -Algorithm SHA256
   ```

   On macOS or Linux: `shasum -a 256 blender_studio_assistant-0.2.0.zip`.
3. In Blender, open **Edit › Preferences › Get Extensions**, click the **⌄** menu at the top right, choose
   **Install from Disk…** and pick the zip. (Dragging the zip into the Blender window works too.)
4. Check that **AI Blender Studio Assistant** is enabled in **Edit › Preferences › Add-ons**.

From the command line instead: `blender --command extension install-file -r user_default -e
blender_studio_assistant-0.2.0.zip`.

**From source** (a clone of this repository):

```sh
mkdir dist
blender --command extension build --source-dir addon/blender_studio_assistant --output-dir dist
blender --command extension install-file -r user_default -e dist/blender_studio_assistant-0.2.0.zip
```

## Step 2: Start the add-on's server

1. In Blender's 3D Viewport, press **N** to open the sidebar and click the **Studio Assistant** tab.
2. Press **Start Server**. The panel shows **Listening on 127.0.0.1:9880**.

![The Studio Assistant tab in Blender's sidebar, with a request waiting for Confirm](images/studio-assistant-panel.png)

The server never starts by itself; you decide when an AI client may connect. **Stop Server** (or closing Blender)
stops it.

The first start creates the **shared password file** that the MCP server needs. You never type or see the password;
both sides read the same file. Its location is shown in **Edit › Preferences › Add-ons › AI Blender Studio
Assistant**. Details: [SECURITY.md](../SECURITY.md#shared-password-protocol-2).

## Step 3: Install the MCP server

**From a release (recommended):** download `blender_studio_assistant_mcp-0.2.0-py3-none-any.whl` from the same
release and run:

```sh
uv tool install blender_studio_assistant_mcp-0.2.0-py3-none-any.whl
```

This puts a `blender-studio-assistant-mcp` command on your PATH. uv downloads its one dependency, the official MCP
Python SDK, into the tool's own environment.

**From source:**

```sh
cd ai-blender-studio-assistant/mcp_server
uv sync
```

This creates `mcp_server/.venv`; nothing is installed anywhere else.

## Step 4: Connect Claude Code

Register the server with Claude Code (replace the path with your own if you installed from source):

```sh
# installed from a release
claude mcp add blender-studio -- blender-studio-assistant-mcp

# from source
claude mcp add blender-studio -- uv --directory /path/to/ai-blender-studio-assistant/mcp_server run blender-studio-assistant-mcp
```

By default Claude Code registers it for the current project folder; add `--scope user` after `add` to use it
everywhere. To pass a setting (see [Settings](#settings)), put `-e NAME=value` after the server name, before `--`,
for example `claude mcp add blender-studio -e BSA_PORT=9890 -- blender-studio-assistant-mcp`.

In Claude Code, `/mcp` lists the server; it should show as connected.

**Claude Desktop** (`claude_desktop_config.json`, merge into the existing `mcpServers`):

```json
{
  "mcpServers": {
    "blender-studio": {
      "command": "uv",
      "args": ["--directory", "/path/to/ai-blender-studio-assistant/mcp_server", "run", "blender-studio-assistant-mcp"]
    }
  }
}
```

(Installed from a release, use `"command": "blender-studio-assistant-mcp"` and no `args`.) Any other MCP client:
start `blender-studio-assistant-mcp` as a stdio server.

## Step 5: Test the connection

With Blender's server started, ask your assistant:

> Call the blender-studio ping tool.

A working setup answers with something like:

```json
{"pong": true, "protocol": 2, "addon_version": "0.2.0", "blender_version": "5.3.0",
 "background": false, "mcp_server_version": "0.2.0"}
```

`addon_version` and `mcp_server_version` must be the same. Then try "Inspect the current Blender scene."

Without an AI client, from a source checkout:

```sh
uv --directory mcp_server run python -c "from blender_studio_assistant_mcp.connection import BlenderConnection; print(BlenderConnection.from_env().request('ping'))"
```

What to try next: the [perfume-bottle walkthrough](DEMO_PERFUME_BOTTLE.md#try-it-with-claude-in-your-own-blender)
and the [tool reference](TOOLS.md). Work in a new or saved file: every change can be undone with Ctrl+Z, but a saved
file is the real safety net.

## Settings

Environment variables for the MCP server:

| Variable | Default | Meaning |
|---|---|---|
| `BSA_PORT` | `9880` | Must match the add-on's **Port** preference. |
| `BSA_HOST` | `127.0.0.1` | Where the add-on listens. |
| `BSA_TIMEOUT` | `30` | Seconds to wait for Blender to answer one call. |
| `BSA_TOKEN_FILE` | per-user file (see [SECURITY.md](../SECURITY.md)) | Where the shared password is. Set it for Blender too if you change it. |

**Port:** 9880 is the default because other Blender MCP add-ons commonly use 9876 and 9877; all of them can run
at the same time. To change it, set **Port** in **Edit › Preferences › Add-ons › AI Blender Studio Assistant**
before pressing Start Server, and give the MCP server the same `BSA_PORT`.

## A separate Blender profile

`apply_transform` and `delete_objects` wait for you to click **Confirm** in Blender. They are **refused** while
add-ons that run arbitrary Python for AI clients (ahujasid's Blender MCP, Blender Lab MCP) are enabled in the same
Blender, because those could click Confirm instead of you ([why](../SECURITY.md#confirmation-in-blender)).

To use them, start Blender with a separate profile that has only AI Blender Studio installed. A profile is a
folder of its own for preferences and add-ons; your normal Blender is not touched.

```powershell
$env:BLENDER_USER_RESOURCES = "$HOME\blender-ai-studio"
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
```

On macOS or Linux: `BLENDER_USER_RESOURCES=~/blender-ai-studio blender`. In that Blender, install the add-on again
(Step 1). The shared password file is per user, not per profile, so the MCP server works with both.

Alternatively, do those two steps by hand in Blender.

## Troubleshooting

| What you see | Cause and fix |
|---|---|
| `Blender is not listening on 127.0.0.1:9880` | Blender is closed, the add-on is disabled, or Start Server was not pressed. Or the ports differ: compare the add-on's Port preference with `BSA_PORT`. |
| `Shared password file not found: …` | Press Start Server in Blender once (it creates the file). If you set `BSA_TOKEN_FILE`, set the same value for Blender. |
| `AuthError: missing or wrong shared password` | The MCP server and Blender read different password files (for example `BSA_TOKEN_FILE` set on one side only). The error names the file the MCP server reads; the add-on's preferences show Blender's. |
| `refused: add-ons that run arbitrary Python for AI clients are enabled …` | Only `apply_transform` and `delete_objects` are affected. Use [a separate Blender profile](#a-separate-blender-profile), or do that step by hand. |
| `status: not_confirmed` | Nobody clicked Confirm in Blender in time (45 s by default). Look for the popup or the Studio Assistant sidebar, then ask again. |
| `Could not start on 127.0.0.1:9880` (in Blender) | Another program uses the port. Choose another port in the preferences and set the same `BSA_PORT`. |
| `Blender did not answer … within 30 s` | Blender is busy, for example rendering or in a modal tool. Wait, or raise `BSA_TIMEOUT`. |
| `CommandError: …` | Blender understood the request but something was wrong; the message says what. Nothing changed. |

## Uninstall

1. In Blender, **Edit › Preferences › Add-ons**: disable and remove AI Blender Studio Assistant.
2. Remove the MCP server from your client: `claude mcp remove blender-studio`.
3. `uv tool uninstall blender-studio-assistant-mcp` (release install), or delete the repository folder (source).
4. Optionally delete the shared password file ([location](../SECURITY.md#shared-password-protocol-2)).
