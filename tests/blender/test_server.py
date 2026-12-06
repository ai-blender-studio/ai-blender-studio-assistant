# SPDX-License-Identifier: GPL-3.0-or-later
"""Socket round trips. A client thread talks to the server while this (main) thread pumps, as the UI timer would."""

import json
import socket
import threading
import time
import unittest
from unittest import mock

import bpy

from blender_studio_assistant import auth, commands, protocol, server

TOKEN = "test-shared-password-0123456789abcdef"  # tests only; the real one comes from auth.py


def exchange(srv, lines, pump=True, timeout=10.0, raw=None):
    """Send raw request lines on one connection; return the decoded responses received.
    raw (a list), if given, also collects the undecoded reply bytes."""
    responses, errors = [], []

    def client():
        try:
            with socket.create_connection(("127.0.0.1", srv.port), timeout=timeout) as s, s.makefile("rb") as f:
                for line in lines:
                    s.sendall(line)
                    resp = f.readline()
                    if not resp:
                        break
                    if raw is not None:
                        raw.append(resp)
                    responses.append(json.loads(resp))
        except OSError as exc:
            errors.append(exc)

    t = threading.Thread(target=client, daemon=True)
    t.start()
    deadline = time.monotonic() + timeout
    while t.is_alive() and time.monotonic() < deadline:
        if pump:
            srv.pump()
        time.sleep(0.005)
    if t.is_alive():
        raise AssertionError("client did not finish")
    return responses, errors


def req(id_, cmd, _token=TOKEN, **params):
    msg = {"id": id_, "cmd": cmd, "params": params}
    if _token is not None:
        msg["token"] = _token
    return (json.dumps(msg) + "\n").encode()


class TestServer(unittest.TestCase):
    def setUp(self):
        self.srv = server.Server(port=0, token=TOKEN)
        self.srv.start()
        self.addCleanup(self.srv.stop)

    def test_binds_localhost_only(self):
        self.assertEqual(self.srv._sock.getsockname()[0], "127.0.0.1")

    def test_ping_and_inspect_on_one_connection(self):
        out, errs = exchange(self.srv, [req(1, "ping"), req("b", "scene.inspect", limit=0)])
        self.assertEqual(errs, [])
        self.assertEqual([r["id"] for r in out], [1, "b"])
        self.assertTrue(all(r["ok"] for r in out))
        self.assertTrue(out[0]["result"]["pong"])
        self.assertEqual(out[1]["result"]["object_count"], 3)

    def test_bad_line_closes_connection(self):
        out, _ = exchange(self.srv, [b"not json\n", req(2, "ping")])
        self.assertEqual(len(out), 1)  # the ping after the bad line is never answered
        self.assertEqual(out[0]["ok"], False)
        self.assertEqual(out[0]["error"]["type"], "ProtocolError")
        self.assertIsNone(out[0]["id"])

    def test_http_request_cannot_smuggle_a_command(self):
        """What a web page's fetch('http://127.0.0.1:<port>', {method: 'POST', body}) would send."""
        calls = []
        blob = (b"POST / HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: text/plain\r\n\r\n"
                + req(1, "count"))
        with mock.patch.dict(commands.COMMANDS, {"count": lambda: calls.append(1) or {}}):
            replies = []

            def client():
                with socket.create_connection(("127.0.0.1", self.srv.port), timeout=5) as s:
                    s.sendall(blob)
                    replies.extend(s.makefile("rb").readlines())  # until the server closes

            t = threading.Thread(target=client, daemon=True)
            t.start()
            deadline = time.monotonic() + 5
            while t.is_alive() and time.monotonic() < deadline:
                self.srv.pump()
                time.sleep(0.005)
        self.assertFalse(t.is_alive())
        self.assertEqual(calls, [])
        self.assertEqual(len(replies), 1)
        self.assertEqual(json.loads(replies[0])["error"]["type"], "ProtocolError")

    def test_overlong_line_is_refused(self):
        out, _ = exchange(self.srv, [b"x" * (protocol.MAX_LINE_BYTES + 10) + b"\n", req(2, "ping")])
        self.assertEqual(len(out), 1)  # connection dropped after the error
        self.assertEqual(out[0]["error"]["type"], "ProtocolError")

    def test_internal_error_has_traceback(self):
        with mock.patch.dict(commands.COMMANDS, {"boom": lambda: 1 / 0}):
            out, _ = exchange(self.srv, [req(1, "boom")])
        self.assertEqual(out[0]["error"]["type"], "ZeroDivisionError")
        self.assertIn("ZeroDivisionError", out[0]["error"]["traceback"])

    def test_non_json_result_is_an_error_not_a_hang(self):
        with mock.patch.dict(commands.COMMANDS, {"obj": lambda: {"x": object()}}):
            out, _ = exchange(self.srv, [req(1, "obj"), req(2, "ping")])
        self.assertEqual(out[0]["error"]["type"], "TypeError")
        self.assertTrue(out[1]["ok"])

    def test_port_in_use(self):
        with self.assertRaises(OSError):
            server.Server(port=self.srv.port).start()

    def test_stop_with_pending_request_does_not_hang_and_frees_port(self):
        port = self.srv.port
        result = {}

        def client():
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
                    s.sendall(req(1, "ping"))
                    result["line"] = s.makefile("rb").readline()
            except OSError as exc:
                result["error"] = exc

        t = threading.Thread(target=client, daemon=True)
        t.start()
        deadline = time.monotonic() + 5
        while self.srv._jobs.qsize() == 0 and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(self.srv._jobs.qsize(), 1)  # queued, never pumped
        self.srv.stop()
        t.join(5)
        self.assertFalse(t.is_alive())
        again = server.Server(port=port)
        again.start()
        again.stop()


class TestSharedPassword(unittest.TestCase):
    def setUp(self):
        self.srv = server.Server(port=0, token=TOKEN)
        self.srv.start()
        self.addCleanup(self.srv.stop)
        self.calls = []
        patcher = mock.patch.dict(commands.COMMANDS, {"count": lambda: self.calls.append(1) or {}})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_password_is_refused_and_closes(self):
        out, _ = exchange(self.srv, [req(1, "count", _token=None), req(2, "count")])
        self.assertEqual(len(out), 1)  # connection closed after the refusal
        self.assertEqual(out[0]["error"]["type"], "AuthError")
        self.assertEqual(self.calls, [])

    def test_wrong_password_is_refused(self):
        for bad in ("wrong", "", TOKEN[:-1], TOKEN + "x", 12345, None):
            with self.subTest(bad=bad):
                out, _ = exchange(self.srv, [req(1, "count", _token=bad)])
                self.assertEqual(out[0]["error"]["type"], "AuthError")
        self.assertEqual(self.calls, [])

    def test_right_password_runs(self):
        out, _ = exchange(self.srv, [req(1, "count"), req(2, "ping")])
        self.assertTrue(all(r["ok"] for r in out))
        self.assertEqual(self.calls, [1])

    def test_password_never_echoed(self):
        raw = []
        with mock.patch.dict(commands.COMMANDS, {"boom": lambda: 1 / 0}):
            exchange(self.srv, [req(1, "ping"), req(2, "nope"), req(3, "boom"), req(4, "ping", x=1)], raw=raw)
        exchange(self.srv, [req(5, "ping", _token=TOKEN + "x")], raw=raw)
        self.assertEqual(len(raw), 5)
        for line in raw:
            self.assertNotIn(TOKEN.encode(), line)

    def test_new_password_takes_effect(self):
        self.srv.set_token("second-password")
        out, _ = exchange(self.srv, [req(1, "ping")])
        self.assertEqual(out[0]["error"]["type"], "AuthError")
        out, _ = exchange(self.srv, [req(2, "ping", _token="second-password")])
        self.assertTrue(out[0]["ok"])

    def test_default_server_uses_password_file(self):
        srv = server.Server(port=0)
        srv.start()
        self.addCleanup(srv.stop)
        out, _ = exchange(srv, [req(1, "ping", _token=auth.read_token())])
        self.assertTrue(out[0]["ok"])


class TestAddonServer(unittest.TestCase):
    def test_start_registers_timer_and_stop_cleans_up(self):
        srv = server.start(port=0)
        self.addCleanup(server.stop)
        self.assertIs(server.current(), srv)
        self.assertTrue(bpy.app.timers.is_registered(server._tick))
        self.assertIs(server.start(port=0), srv)  # second start is a no-op
        server.stop()
        self.assertIsNone(server.current())
        self.assertFalse(bpy.app.timers.is_registered(server._tick))
