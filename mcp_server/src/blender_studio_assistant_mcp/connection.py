# SPDX-License-Identifier: GPL-3.0-or-later
"""Blocking client for the add-on's line-JSON protocol (see addon/.../protocol.py).

One TCP connection per request: simple, and a restarted Blender never leaves a stale socket behind.
Every request carries the shared password, read from its file on every request, so a password regenerated in
Blender works at once. The password is never logged and never appears in an error message.
"""

import json
import os
import socket
import sys
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9880
# shortcut: one timeout for every command; long renders (milestone M3) will need a per-call value.
DEFAULT_TIMEOUT = 30.0
MAX_REPLY_BYTES = 64 << 20


def default_token_path():
    """Same location as the add-on's auth.token_path() (tests check they agree)."""
    override = os.environ.get("BSA_TOKEN_FILE")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "ai-blender-studio" / "token"


class BlenderError(Exception):
    """Blender could not be reached, or it answered with an error. The message is meant for the AI client."""


class BlenderConnection:
    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=DEFAULT_TIMEOUT, token_file=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.token_file = Path(token_file) if token_file else default_token_path()

    @classmethod
    def from_env(cls):
        return cls(
            os.environ.get("BSA_HOST", DEFAULT_HOST),
            int(os.environ.get("BSA_PORT", DEFAULT_PORT)),
            float(os.environ.get("BSA_TIMEOUT", DEFAULT_TIMEOUT)),
        )

    def _token(self):
        try:
            token = self.token_file.read_text(encoding="ascii").strip()
        except FileNotFoundError:
            token = ""
        except OSError as exc:
            raise BlenderError(f"Cannot read the shared password file {self.token_file}: {exc.strerror}") from None
        if not token:
            raise BlenderError(
                f"Shared password file not found: {self.token_file}. Press Start Server in Blender once "
                "(it creates the file), or set BSA_TOKEN_FILE to the file Blender uses "
                "(shown in Blender: Preferences > Add-ons > AI Blender Studio Assistant).")
        return token

    def request(self, cmd, params=None):
        """Send one command and return its result, or raise BlenderError."""
        line = (json.dumps({"id": 1, "cmd": cmd, "params": params or {}, "token": self._token()}) + "\n").encode("utf-8")
        where = f"{self.host}:{self.port}"
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock, \
                    sock.makefile("rb") as reader:
                sock.sendall(line)
                reply = reader.readline(MAX_REPLY_BYTES)
        except ConnectionRefusedError:
            raise BlenderError(
                f"Blender is not listening on {where}. Open Blender, enable the AI Blender Studio Assistant "
                "add-on and press Start Server (3D View sidebar > Studio Assistant)."
            ) from None
        except TimeoutError:
            raise BlenderError(f"Blender did not answer {cmd!r} within {self.timeout:g} s; it may be busy.") from None
        except OSError as exc:
            raise BlenderError(f"Connection to Blender at {where} failed: {exc}") from None
        if not reply.endswith(b"\n"):
            raise BlenderError("Blender closed the connection without a complete answer.")
        try:
            msg = json.loads(reply)
        except ValueError as exc:
            raise BlenderError(f"Blender sent an unreadable answer: {exc}") from None
        if msg.get("ok"):
            return msg.get("result")
        err = msg.get("error") or {}
        text = f"{err.get('type', 'Error')}: {err.get('message', '')}"
        if err.get("type") == "AuthError":
            text += (f". This MCP server reads {self.token_file}; Blender shows its file in Preferences > Add-ons > "
                     "AI Blender Studio Assistant. Both must be the same file.")
        if err.get("traceback"):
            text += "\n" + err["traceback"]
        raise BlenderError(text)
