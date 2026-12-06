# Security policy

## Supported versions

| Version | Supported |
|---|---|
| 0.2.x | yes |
| < 0.2 | no (0.1.0 was never released) |

The project is young (before 1.0). Only the latest release receives fixes.

## Reporting a vulnerability

Please do **not** open a public issue. Use GitHub's private vulnerability reporting:
[report a vulnerability](https://github.com/ai-blender-studio/ai-blender-studio-assistant/security/advisories/new)
(the repository's **Security** tab › **Report a vulnerability**). You will get an answer as soon as a maintainer
can look at it, and credit in the release notes if you want it.

## Security model

This section describes what the add-on and the MCP server do, so you can judge the risk on your computer. It says
what each protection covers and what it does not. Nothing here has been audited by a third party.

### What runs where

- The **Blender add-on** opens a TCP server on **127.0.0.1 only** (port 9880 by default), and only after you press
  **Start Server** in Blender. It does not start by itself. **Stop Server**, or disabling the add-on, closes it.
- The **MCP server** runs as a separate process started by your AI client. It connects only to the add-on; it makes
  no other network connections.
- There is **no tool or command that runs arbitrary Python**. Each command is a fixed function whose parameters are
  checked inside Blender, even when the MCP server already checked them.

### Shared password (protocol 2)

Since protocol 2 (v0.2.0) every request must carry a shared password; requests without it are refused.

- **Generation:** `secrets.token_urlsafe(32)`, 256 random bits from the operating system's secure random source,
  created the first time you press Start Server.
- **Storage:** one file per user, outside any project and outside this repository:

  | System | File |
  |---|---|
  | Windows | `%APPDATA%\ai-blender-studio\token` |
  | macOS | `~/Library/Application Support/ai-blender-studio/token` |
  | Linux | `$XDG_CONFIG_HOME/ai-blender-studio/token` (default `~/.config/ai-blender-studio/token`) |

  The environment variable `BSA_TOKEN_FILE` moves it (both the add-on and the MCP server honour it). The add-on's
  preferences (**Edit › Preferences › Add-ons › AI Blender Studio Assistant**) show the file's location, never its
  content.
- **File permissions:** the file is written atomically. On Linux and macOS it is readable by your user only (0600),
  and a folder the add-on creates for it gets 0700; an existing folder is never changed. On Windows the
  permissions of your user profile folder apply; the add-on does not set its own.
- **Use:** the MCP server reads the file on every request, so a regenerated password works at once. The add-on
  compares passwords in constant time (`hmac.compare_digest`).
- **Never shown:** the password is not printed, logged, or returned by any command, and error messages name the
  file, not its content. Automated tests check that it never appears in any tool result.
- **Regeneration:** **Edit › Preferences › Add-ons › AI Blender Studio Assistant › Regenerate Shared Password**
  writes a new random password; a running server uses it immediately. Do this if you think the file was copied.

What it protects against: other programs and web pages that do not have the password, including other software on
your computer that sends requests to port 9880. What it does **not** protect against: software running as your own
user account, which can read the password file (as it could read any of your files), and, on Windows, anything
that has access to your user profile.

### Requests

- One JSON object per line, at most 1 MiB. A line that is not a valid request, or has a missing or wrong password,
  gets one error reply, then the connection is closed.
- This also stops web pages: a page that makes your browser send a request to `http://127.0.0.1:9880` sends HTTP
  headers first, which are not a valid request, so the connection is closed before anything else is read. A test
  checks this.
- Commands run one at a time on Blender's main thread; socket threads never touch Blender's data.

### Confirmation in Blender

Two tools rewrite or remove data: `apply_transform` and `delete_objects`. They never act when called. They create a
request that a person must confirm in Blender: a popup and the **Studio Assistant** sidebar show what will change,
with **Confirm** and **Cancel**.

What this guarantees:

- **No command over the connection can confirm a request.** The add-on has no such command; clients can only ask
  for a request's status or cancel it. An AI client using this MCP server cannot approve its own request.
- A request expires a few seconds after the MCP server stops waiting for it, and every waiting request is cancelled
  when another file is opened, so a request can never act on a different project.
- Before running, a confirmed request checks the scene again; if something changed (for example an object was
  deleted meanwhile), it does nothing and reports why.

What it **cannot** guarantee:

- The Confirm button calls an operator, and **any Python running inside the same Blender can call that operator
  too**. The add-on cannot tell that apart from a click. Genuine human confirmation therefore holds only in a
  Blender session where nothing else runs arbitrary Python for an AI.
- To make that rule enforceable, `apply_transform` and `delete_objects` are **refused while a known code-running AI
  add-on is enabled** in that Blender, checked when the request is made and again when it is confirmed. Today
  that list is ahujasid's **Blender MCP** and **Blender Lab MCP** (recognised by their display names, and Blender
  Lab MCP also by its extension id `mcp`). This is a policy check, not a security boundary: a renamed or unknown
  add-on that executes code is not recognised, and the check refuses even when those add-ons' servers are not
  running (being enabled is enough).
- **Recommendation:** for destructive tools, run Blender with a separate profile that has only AI Blender Studio
  installed, by starting Blender with the environment variable `BLENDER_USER_RESOURCES` pointing to a folder of its
  own ([INSTALL.md](docs/INSTALL.md#a-separate-blender-profile)). Disabling the other add-ons in Preferences also
  works, but if **Save & Load › Auto-Save Preferences** is on, that change is saved permanently.

### Changes that run without confirmation

All other tools that change the scene run at once. Each adds exactly one undo step (Ctrl+Z in Blender takes it
back), and each refuses to change data that other objects share unless the client passes `allow_shared: true`.
That flag is set by the AI client: it is an explicit opt-in, **not** proof that you agreed. The tool descriptions
tell the client to pass it only after you agreed, and results list everything that was changed. If you want
shared-data changes or other changes to require a click in Blender, open an issue.

### Recommendations

- Start the server only when you use it, and stop it afterwards.
- Do not start it on a computer whose other users or software you do not trust.
- Work on a copy, or save first: undo covers what the tools change, but a saved file is the real safety net.
- Keep the add-on and the MCP server at the same version.
