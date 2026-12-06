# SPDX-License-Identifier: GPL-3.0-or-later
"""Wire format between the MCP server and this add-on. No bpy here, so it is testable anywhere.

One JSON object per line, UTF-8:
    request:  {"id": <any>, "cmd": "<name>", "params": {...}, "token": "<shared password>"}
    response: {"id": <same>, "ok": true,  "result": {...}}
              {"id": <same>, "ok": false, "error": {"type": "...", "message": "...", "traceback": "..."?}}
A line that is not a valid request, or has a missing or wrong token, gets one error response, then the server
closes the connection. Error messages never contain the request line or the token.

Protocol 2 (v0.2) added the token; protocol 1 had none.
"""

import json

PROTOCOL_VERSION = 2
MAX_LINE_BYTES = 1 << 20  # 1 MiB: a request is a command name plus small params


class ProtocolError(Exception):
    """The request line could not be understood."""


class AuthError(Exception):
    """The request did not carry the right shared password."""


def decode_request(line):
    """Return (id, cmd, params, token) from one request line (bytes), or raise ProtocolError."""
    try:
        msg = json.loads(line)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"invalid JSON: {exc}") from None
    if not isinstance(msg, dict):
        raise ProtocolError("request must be a JSON object")
    cmd = msg.get("cmd")
    params = msg.get("params", {})
    if not isinstance(cmd, str) or not cmd:
        raise ProtocolError('"cmd" must be a non-empty string')
    if not isinstance(params, dict):
        raise ProtocolError('"params" must be a JSON object')
    return msg.get("id"), cmd, params, msg.get("token")


def encode_response(req_id, result=None, error=None):
    """Encode one response line. Pass error (a dict) for a failure, else result."""
    if error is None:
        msg = {"id": req_id, "ok": True, "result": result}
    else:
        msg = {"id": req_id, "ok": False, "error": error}
    return (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")


def error_dict(exc, traceback_text=None):
    err = {"type": type(exc).__name__, "message": str(exc)}
    if traceback_text:
        err["traceback"] = traceback_text
    return err
