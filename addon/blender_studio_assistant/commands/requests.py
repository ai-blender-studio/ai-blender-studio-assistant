# SPDX-License-Identifier: GPL-3.0-or-later
"""Socket commands for requests that wait for a person's confirmation in Blender.

Deliberately there is no confirm command: only Blender's UI can confirm (pending.py). The socket can read a
request's status or cancel it, which never runs anything.
"""

from .. import pending
from .base import CommandError, text


def _get(request_id):
    text(request_id, "request_id")
    req = pending.get(request_id)
    if req is None:
        raise CommandError(f"no request {request_id!r} (unknown, or finished long ago)")
    return req


def request_status(request_id):
    """Status of a request: awaiting_confirmation, executed (with result), failed, cancelled or expired."""
    return pending.describe(_get(request_id))


def request_cancel(request_id):
    """Cancel a request that is still waiting. Finished requests are left as they are."""
    _get(request_id)
    return pending.describe(pending.cancel(request_id))
