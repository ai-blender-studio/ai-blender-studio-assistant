# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared password between this add-on and the MCP server. Standard library only (no bpy), so the MCP
server's tests can check that both sides compute the same file location.

The password is a random token (secrets.token_urlsafe, 256 bits) in a per-user file, outside any project:
    Windows  %APPDATA%\\ai-blender-studio\\token
    macOS    ~/Library/Application Support/ai-blender-studio/token
    Linux    $XDG_CONFIG_HOME/ai-blender-studio/token   (default ~/.config/ai-blender-studio/token)
BSA_TOKEN_FILE overrides the location (both sides honour it). The token is never printed, logged or
returned by any command; error messages name the file, never its content.
"""

import hmac
import os
import secrets
import sys
import tempfile
from pathlib import Path

APP_DIR = "ai-blender-studio"
TOKEN_BYTES = 32


def token_path():
    override = os.environ.get("BSA_TOKEN_FILE")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / APP_DIR / "token"


def _write(path, token):
    """Write atomically. mkstemp creates the file readable by this user only (0600 on POSIX); on Windows the
    per-user profile folder's permissions apply. A folder that already exists is never changed; one created
    here gets 0700 on POSIX."""
    if not path.parent.exists():
        path.parent.mkdir(parents=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".token-")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(token + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_token(path=None):
    """The current token, or None when the file does not exist (or is empty)."""
    path = Path(path) if path else token_path()
    try:
        token = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return None
    return token or None


def load_or_create(path=None):
    path = Path(path) if path else token_path()
    token = read_token(path)
    if token is None:
        token = secrets.token_urlsafe(TOKEN_BYTES)
        _write(path, token)
    return token


def regenerate(path=None):
    """Replace the token. Clients that read the file per request (the MCP server does) keep working."""
    path = Path(path) if path else token_path()
    token = secrets.token_urlsafe(TOKEN_BYTES)
    _write(path, token)
    return token


def matches(expected, given):
    """Constant-time comparison, so response timing reveals nothing about the token."""
    return isinstance(given, str) and hmac.compare_digest(expected.encode("utf-8"), given.encode("utf-8"))
