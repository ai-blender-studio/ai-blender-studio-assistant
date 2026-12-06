# SPDX-License-Identifier: GPL-3.0-or-later
"""Local TCP server. Socket threads never touch bpy: they queue jobs, and pump() runs them on the main thread.

In the Blender UI a bpy.app.timers callback calls pump(). Tests call pump() directly, because timers
do not fire in `blender --background --python` (Blender exits when the script ends).

Every request must carry the shared password (auth.py); the socket thread checks it before anything is queued.
"""

import queue
import socket
import threading

import bpy

from . import auth, protocol
from .commands import dispatch

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9880
TIMER_INTERVAL = 0.05  # seconds between pumps in the UI


class _Job:
    __slots__ = ("cmd", "params", "result", "error", "done")

    def __init__(self, cmd, params):
        self.cmd = cmd
        self.params = params
        self.result = None
        self.error = None
        self.done = threading.Event()


class Server:
    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT, token=None):
        """token: the shared password; None reads (or creates) it from auth.token_path() at start()."""
        self.host = host
        self.port = port
        self._token = token
        self._sock = None
        self._accept_thread = None
        self._jobs = queue.Queue()
        self._stopping = threading.Event()
        self._conns = set()
        self._conns_lock = threading.Lock()

    @property
    def running(self):
        return self._sock is not None

    def set_token(self, token):
        """Use a new shared password from now on (after it was regenerated)."""
        self._token = token

    def start(self):
        """Bind and start accepting. Raises OSError if the port is taken or the password file can't be written."""
        if self.running:
            return
        if self._token is None:
            self._token = auth.load_or_create()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: no other socket may bind this port
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:  # POSIX: restart at once despite old connections in TIME_WAIT; a second listener still fails
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.listen()
        except OSError:
            sock.close()
            raise
        sock.settimeout(0.5)  # lets the accept loop notice stop()
        self.port = sock.getsockname()[1]  # real port when 0 was asked for
        self._sock = sock
        self._stopping.clear()
        self._accept_thread = threading.Thread(target=self._accept_loop, name="bsa-accept", daemon=True)
        self._accept_thread.start()

    def stop(self):
        """Stop accepting, drop open connections, fail queued jobs. Call from the main thread."""
        if not self.running:
            return
        self._stopping.set()
        self._sock.close()
        with self._conns_lock:
            for conn in self._conns:
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        self._accept_thread.join(timeout=2)
        self._sock = None
        while True:
            try:
                job = self._jobs.get_nowait()
            except queue.Empty:
                break
            job.error = protocol.error_dict(RuntimeError("server stopped"))
            job.done.set()

    def pump(self, max_jobs=50):
        """Run queued jobs on the calling thread, which must be Blender's main thread. Returns how many ran."""
        ran = 0
        while ran < max_jobs:
            try:
                job = self._jobs.get_nowait()
            except queue.Empty:
                break
            job.result, job.error = dispatch(job.cmd, job.params)
            job.done.set()
            ran += 1
        return ran

    # --- socket threads: no bpy below this line ---

    def _accept_loop(self):
        while not self._stopping.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break  # listening socket closed by stop()
            conn.settimeout(None)
            threading.Thread(target=self._serve_conn, args=(conn,), name="bsa-conn", daemon=True).start()

    def _serve_conn(self, conn):
        with self._conns_lock:
            self._conns.add(conn)
        try:
            with conn, conn.makefile("rb") as reader:
                while not self._stopping.is_set():
                    line = reader.readline(protocol.MAX_LINE_BYTES + 1)
                    if not line:
                        break  # client closed
                    if len(line) > protocol.MAX_LINE_BYTES:
                        err = protocol.ProtocolError(f"request line longer than {protocol.MAX_LINE_BYTES} bytes")
                        conn.sendall(protocol.encode_response(None, error=protocol.error_dict(err)))
                        break  # the rest of the line is unreadable; drop the connection
                    if line.strip():
                        reply, keep_open = self._handle_line(line)
                        conn.sendall(reply)
                        if not keep_open:
                            break
        except OSError:
            pass  # client vanished or server stopped
        finally:
            with self._conns_lock:
                self._conns.discard(conn)

    def _handle_line(self, line):
        """Return (reply bytes, keep the connection open)."""
        try:
            req_id, cmd, params, token = protocol.decode_request(line)
        except protocol.ProtocolError as exc:
            # Close on the first bad line: a web page POSTing to 127.0.0.1 sends HTTP headers first,
            # so it can never reach a command line smuggled into the request body.
            return protocol.encode_response(None, error=protocol.error_dict(exc)), False
        if not auth.matches(self._token, token):
            err = protocol.AuthError("missing or wrong shared password; nothing was run")
            return protocol.encode_response(req_id, error=protocol.error_dict(err)), False
        job = _Job(cmd, params)
        self._jobs.put(job)
        while not job.done.wait(0.2):
            if self._stopping.is_set():
                return protocol.encode_response(req_id, error=protocol.error_dict(RuntimeError("server stopped"))), False
        try:
            return protocol.encode_response(req_id, job.result, job.error), True
        except (TypeError, ValueError) as exc:  # a command returned something JSON can't hold
            err = protocol.error_dict(TypeError(f"command {cmd!r} returned a non-JSON result: {exc}"))
            return protocol.encode_response(req_id, error=err), True


# --- the add-on's single server instance, pumped by a timer in the UI ---

_server = None


def _tick():
    if _server is None:
        return None  # unregisters the timer
    _server.pump()
    return TIMER_INTERVAL


def start(port=DEFAULT_PORT):
    """Start the add-on's server (no-op if running). Raises OSError if the port is taken."""
    global _server
    if _server is None:
        srv = Server(port=port)
        srv.start()
        _server = srv
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.0, persistent=True)
    return _server


def stop():
    global _server
    if _server is not None:
        _server.stop()
        _server = None
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)


def current():
    return _server
