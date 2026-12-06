# Installation and configuration

There are two parts: the **Blender add-on**, which runs inside Blender, and the **MCP server**, which your AI
client starts. Install both.

The commands below write `blender`. If Blender is not on your PATH, use its full path instead, for example
`"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"` on Windows or
`/Applications/Blender.app/Contents/MacOS/Blender` on macOS.

## 1. Blender add-on

Requires Blender 5.0 or newer.

**From a release** (once releases exist): download `blender_studio_assistant-<version>.zip` from the
[Releases page](https://github.com/ai-blender-studio/ai-blender-studio-assistant/releases) and check it against
`SHA256SUMS` from the same release. Then either drag the zip into
Blender, use **Edit › Preferences › Get Extensions › ⌄ › Install from Disk…**, or run:

```sh
blender --command extension install-file -r user_default -e blender_studio_assistant-<version>.zip
```

**From source:**

```sh
mkdir dist
blender --command extension build --source-dir addon/blender_studio_assistant --output-dir dist
blender --command extension install-file -r user_default -e dist/blender_studio_assistant-<version>.zip
```

### Starting the server

Open the 3D Viewport sidebar (`N`), select the **Studio Assistant** tab and press **Start Server**. The panel
shows the address it listens on. **Stop Server** stops it, and disabling the add-on stops it too.

The server does not start by itself when Blender opens. You decide when an AI client may connect.

### Port

The default is **9880**, chosen because other Blender MCP add-ons commonly use 9876 and 9877. To change it, open
**Edit › Preferences › Add-ons › AI Blender Studio Assistant** and set **Port** before pressing Start Server.
If you change it, give the MCP server the same port with `BSA_PORT` (see below).

## 2. MCP server

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). From the repository:

```sh
cd mcp_server
uv sync
```

This creates `mcp_server/.venv` with the server and its one dependency, the MCP Python SDK. Nothing is installed
anywhere else.

From a release wheel instead: `uv tool install blender_studio_assistant_mcp-<version>-py3-none-any.whl`, which
puts a `blender-studio-assistant-mcp` command on your PATH.

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `BSA_HOST` | `127.0.0.1` | Where the add-on listens. |
| `BSA_PORT` | `9880` | Must match the add-on's Port preference. |
| `BSA_TIMEOUT` | `30` | Seconds to wait for Blender to answer one tool call. |

## 3. Connect your MCP client

The server speaks MCP over stdio, so any MCP client can start it. Replace the path with your own checkout.

**Claude Code:**

```sh
claude mcp add blender-studio -- uv --directory /path/to/ai-blender-studio-assistant/mcp_server run blender-studio-assistant-mcp
```

With a different port, put `-e BSA_PORT=9890` after the server name, before `--`.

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

**Other clients:** run `uv --directory <path>/mcp_server run blender-studio-assistant-mcp` as a stdio server, or
the installed `blender-studio-assistant-mcp` command.

## Check the setup

Ask your assistant to call the `ping` tool. A working setup returns something like:

```json
{"pong": true, "protocol": 1, "addon_version": "0.1.0", "blender_version": "5.3.0",
 "background": false, "mcp_server_version": "0.1.0"}
```

Keep `addon_version` and `mcp_server_version` the same; they are released together.

## Troubleshooting

| Message | Cause and fix |
|---|---|
| `Blender is not listening on 127.0.0.1:9880` | Blender is closed, the add-on is disabled, or Start Server was not pressed. Or the ports differ: compare the add-on's Port preference with `BSA_PORT`. |
| `Could not start on 127.0.0.1:9880` (in Blender) | Another program uses the port. Pick another port in the preferences and set the same `BSA_PORT`. |
| `Blender did not answer ... within 30 s` | Blender is busy, for example rendering or in a modal tool. Wait, or raise `BSA_TIMEOUT`. |
| `CommandError: ...` | Blender understood the request but a value was wrong. The message says which one. |

## Uninstall

Disable and remove the add-on in **Edit › Preferences › Add-ons**, remove the `blender-studio` entry from your
MCP client, and delete the repository folder (or `uv tool uninstall blender-studio-assistant-mcp`).
