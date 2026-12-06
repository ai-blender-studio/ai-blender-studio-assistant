# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from blender_studio_assistant import protocol


class TestProtocol(unittest.TestCase):
    def test_decode_valid(self):
        self.assertEqual(protocol.decode_request(b'{"id": 7, "cmd": "ping"}\n'), (7, "ping", {}, None))
        self.assertEqual(protocol.decode_request(b'{"cmd": "x", "params": {"a": 1}, "token": "t"}'),
                         (None, "x", {"a": 1}, "t"))
        self.assertEqual(protocol.PROTOCOL_VERSION, 2)

    def test_decode_rejects(self):
        for line in (b"nope", b"[1]", b'{"cmd": ""}', b'{"cmd": 3}', b'{"cmd": "x", "params": []}', b"\xff\xfe"):
            with self.subTest(line=line), self.assertRaises(protocol.ProtocolError):
                protocol.decode_request(line)

    def test_encode(self):
        ok = json.loads(protocol.encode_response(1, {"a": "é"}))
        self.assertEqual(ok, {"id": 1, "ok": True, "result": {"a": "é"}})
        err = json.loads(protocol.encode_response(2, error=protocol.error_dict(ValueError("bad"), "tb")))
        self.assertEqual(err, {"id": 2, "ok": False, "error": {"type": "ValueError", "message": "bad", "traceback": "tb"}})
        self.assertTrue(protocol.encode_response(1, {}).endswith(b"\n"))
