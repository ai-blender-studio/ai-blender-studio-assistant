# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside a throwaway `blender --background`. Serves the add-on from this repo on BSA_PORT and pumps on the
main thread (timers do not fire in --background) until BSA_STOP_FILE exists or 60 s pass."""

import os
import sys
import time
from pathlib import Path

if not os.environ.get("BSA_TOKEN_FILE"):
    sys.exit("BSA_TOKEN_FILE must point to a temporary password file; tests never use the real one")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "addon"))
from blender_studio_assistant import server  # noqa: E402

srv = server.Server(port=int(os.environ["BSA_PORT"]))  # creates the password in BSA_TOKEN_FILE
srv.start()
print("BSA_READY", srv.port, flush=True)
deadline = time.monotonic() + 60
stop_file = Path(os.environ["BSA_STOP_FILE"])
while time.monotonic() < deadline and not stop_file.exists():
    srv.pump()
    time.sleep(0.01)
srv.stop()
