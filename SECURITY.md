# Security policy

## Supported versions

The project is in early development. Only the latest release receives fixes.

## Reporting a vulnerability

Please do **not** open a public issue. Use GitHub's private vulnerability reporting:
[report a vulnerability](https://github.com/ai-blender-studio/ai-blender-studio-assistant/security/advisories/new)
(the repository's **Security** tab › **Report a vulnerability**). You will get an answer as soon as a maintainer can look at it,
and credit in the release notes if you want it.

## Security model

What the add-on does, so you can judge the risk on your machine:

- It listens on **127.0.0.1 only**, port 9880 by default, and only after you press **Start Server**.
- It has **no authentication**. Any program running on the same computer can connect and send commands, as with
  other Blender MCP add-ons. Do not start the server on a shared machine whose other users you do not trust.
- **Browser protection:** a line that is not a valid request gets one error reply and the connection is closed.
  This stops a web page from reaching the add-on with a request to `http://127.0.0.1:9880`, because the HTTP
  headers come before any command it could hide in the body. A test checks this.
- There is **no command that runs arbitrary Python**. Commands are fixed functions with checked parameters.
- Requests are limited to 1 MiB per line.
- The MCP server makes no network connections other than to the add-on.

Planned before the first tools that change or delete things: an optional shared token between the MCP server
and the add-on.
