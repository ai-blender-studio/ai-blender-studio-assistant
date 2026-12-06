# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside a throwaway `blender --background`. Serves the add-on from this repo on BSA_PORT and pumps on the
main thread (timers do not fire in --background) until BSA_STOP_FILE exists or BSA_SERVE_SECONDS (default 60) pass.

Test-only options, all off unless their environment variable is set:
- BSA_TEST_PERSON_CONFIRMS: request summaries, separated by '|', that a simulated person confirms in Blender. Test
  code here calls pending.confirm, the function the Confirm button's operator calls; only exact summaries on this
  list, each once, after the request has waited 1 s (so the MCP side is already polling). Nothing else is
  confirmed, and nothing outside Blender can confirm.
- BSA_STATE_FILE: at stop, write data-block counts and every data-block nothing uses (Blender drops those when it
  saves, so leaks must be looked for before saving).
- BSA_SAVE_BLEND: at stop, save this throwaway scene to that path (a temporary folder; never a user's file).
"""

import json
import os
import sys
import time
from pathlib import Path

if not os.environ.get("BSA_TOKEN_FILE"):
    sys.exit("BSA_TOKEN_FILE must point to a temporary password file; tests never use the real one")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "addon"))
import bpy  # noqa: E402

from blender_studio_assistant import pending, server  # noqa: E402

DATA = ("objects", "meshes", "materials", "cameras", "lights", "collections", "node_groups", "images", "actions")


def unused():
    return {k: sorted(i.name for i in getattr(bpy.data, k) if i.users == 0) for k in DATA}


unused_at_start = unused()  # the factory file already has some (e.g. a Grease Pencil material)
srv = server.Server(port=int(os.environ["BSA_PORT"]))  # creates the password in BSA_TOKEN_FILE
srv.start()
print("BSA_READY", srv.port, flush=True)
deadline = time.monotonic() + float(os.environ.get("BSA_SERVE_SECONDS", "60"))
stop_file = Path(os.environ["BSA_STOP_FILE"])
person = [s for s in os.environ.get("BSA_TEST_PERSON_CONFIRMS", "").split("|") if s]
first_seen = {}
while time.monotonic() < deadline and not stop_file.exists():
    srv.pump()
    for req in pending.waiting():
        if req.summary in person and time.monotonic() - first_seen.setdefault(req.id, time.monotonic()) > 1.0:
            person.remove(req.summary)  # each allowed summary once
            done = pending.confirm(req.id)
            print("BSA_PERSON_CONFIRMED", json.dumps({"summary": req.summary, "status": done.status,
                                                      "error": done.error}), flush=True)
    time.sleep(0.01)
srv.stop()

if os.environ.get("BSA_STATE_FILE"):
    state = {"counts": {k: len(getattr(bpy.data, k)) for k in DATA},
             "unused_at_start": unused_at_start, "unused": unused(),
             "unconfirmed_allowed": person}
    Path(os.environ["BSA_STATE_FILE"]).write_text(json.dumps(state, indent=2), "utf-8")
if os.environ.get("BSA_SAVE_BLEND"):
    bpy.ops.wm.save_as_mainfile(filepath=os.environ["BSA_SAVE_BLEND"])
