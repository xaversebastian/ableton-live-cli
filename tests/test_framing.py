"""Wire format: [4-byte big-endian uint32 length][UTF-8 JSON], 8 MB cap.

Covers both ends: the Remote Script (TechnoMCP/server.py) and the MCP-side
client (server/bridge.py), plus the response envelope built by
TCPServer._process.
"""
import json
import socket
import struct
import threading
import unittest
from unittest import mock

import _support  # noqa: F401  (paths + Live stubs)
from _support import ChunkedSocket, InlineCS, frame

from TechnoMCP import server as remote
from server import bridge

# (label, recv_frame, send_frame) for both implementations
IMPLS = (
    ("remote", remote.recv_frame, remote.send_frame),
    ("bridge", bridge._recv_frame, bridge._send_frame),
)

BODY = json.dumps({"id": 1, "op": "get", "path": "song.tracks.0.name", "name": "Bäss–Ø"},
                  ensure_ascii=False).encode("utf-8")


class FrameEncodingTests(unittest.TestCase):
    def test_send_frame_prefixes_big_endian_byte_length(self):
        self.assertNotEqual(len(BODY), len(BODY.decode("utf-8")))  # non-ASCII on purpose
        for label, _recv, send in IMPLS:
            with self.subTest(impl=label):
                sock = ChunkedSocket()
                send(sock, BODY)
                self.assertEqual(bytes(sock.sent[:4]), struct.pack(">I", len(BODY)))
                self.assertEqual(bytes(sock.sent[4:]), BODY)

    def test_recv_frame_reassembles_byte_by_byte_delivery(self):
        for label, recv, _send in IMPLS:
            with self.subTest(impl=label):
                sock = ChunkedSocket(frame(BODY), max_chunk=1)
                self.assertEqual(recv(sock), BODY)
                self.assertGreater(len(sock.recv_sizes), len(BODY))

    def test_back_to_back_frames_are_not_over_read(self):
        second = b'{"id": 2}'
        for label, recv, _send in IMPLS:
            with self.subTest(impl=label):
                sock = ChunkedSocket(frame(BODY) + frame(second) + b"\x00\x00")
                self.assertEqual(recv(sock), BODY)
                self.assertEqual(recv(sock), second)
                self.assertEqual(sock.remaining, b"\x00\x00")

    def test_remote_treats_truncated_stream_as_disconnect(self):
        full = frame(BODY)
        for label, data in (("empty", b""), ("mid-header", full[:2]), ("mid-body", full[:10])):
            with self.subTest(cut=label):
                self.assertIsNone(remote.recv_frame(ChunkedSocket(data, max_chunk=4)))

    def test_bridge_raises_eof_on_truncated_stream(self):
        full = frame(BODY)
        for label, data in (("empty", b""), ("mid-header", full[:2]), ("mid-body", full[:10])):
            with self.subTest(cut=label):
                with self.assertRaises(EOFError):
                    bridge._recv_frame(ChunkedSocket(data, max_chunk=4))

    def test_cap_is_8_mib_on_both_sides_and_checked_before_reading_body(self):
        cap = 8 * 1024 * 1024
        self.assertEqual(remote.MAX_FRAME, cap)
        self.assertEqual(bridge.MAX_FRAME, cap)
        at_cap = b"x" * cap
        for label, recv, _send in IMPLS:
            with self.subTest(impl=label, size="cap"):
                self.assertEqual(len(recv(ChunkedSocket(frame(at_cap)))), cap)
            with self.subTest(impl=label, size="cap+1"):
                sock = ChunkedSocket(struct.pack(">I", cap + 1) + b"y" * 64)
                with self.assertRaisesRegex(ValueError, "frame too large"):
                    recv(sock)
                self.assertEqual(sock.recv_sizes, [4], "body must not be read past the cap")

    def test_bridge_and_remote_frames_interoperate_over_socketpair(self):
        big = json.dumps({"id": 9, "ok": True, "result": ["Ärger-Kick"] * 60000},
                         ensure_ascii=False).encode("utf-8")
        self.assertGreater(len(big), 512 * 1024)  # larger than any socket buffer
        a, b = socket.socketpair()
        a.settimeout(10)
        b.settimeout(10)
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        cases = (
            ("bridge->remote", bridge._send_frame, a, remote.recv_frame, b),
            ("remote->bridge", remote.send_frame, b, bridge._recv_frame, a),
        )
        for label, send, send_sock, recv, recv_sock in cases:
            with self.subTest(direction=label):
                sender = threading.Thread(target=send, args=(send_sock, big))
                sender.start()
                received = recv(recv_sock)
                sender.join(5)
                self.assertEqual(received, big)


class ResponseEnvelopeTests(unittest.TestCase):
    def process(self, body, cs=None):
        srv = remote.TCPServer(cs or InlineCS())
        raw = srv._process(body)
        self.assertIsInstance(raw, bytes)
        return json.loads(raw.decode("utf-8"))

    def test_success_envelope_carries_request_id_and_result(self):
        resp = self.process(b'{"id": 7, "op": "ping"}')
        self.assertEqual(resp, {"id": 7, "ok": True, "result": {"pong": True}})

    def test_malformed_requests_become_error_envelopes(self):
        cases = (
            ("invalid json", b'{"id": 3, "op": ', None),
            ("not utf-8", b'{"id": 3, "op": "\xff"}', None),
            ("json array", b'[1, 2, 3]', None),
            ("missing op", b'{"id": 4}', 4),
        )
        for label, body, expected_id in cases:
            with self.subTest(case=label):
                resp = self.process(body)
                self.assertEqual(set(resp), {"id", "ok", "error", "trace"})
                self.assertIs(resp["ok"], False)
                self.assertEqual(resp["id"], expected_id)
                self.assertTrue(resp["error"])
                self.assertIn("Traceback", resp["trace"])

    def test_failed_operation_keeps_request_id(self):
        resp = self.process(b'{"id": 11, "op": "get", "path": "song.no_such_prop"}')
        self.assertEqual(resp["id"], 11)
        self.assertIs(resp["ok"], False)
        self.assertIn("no_such_prop", resp["error"])
        self.assertIn("Traceback", resp["trace"])

    def test_unserializable_result_still_gets_an_error_envelope(self):
        """A result that is not JSON-serializable must come back as an error
        envelope instead of closing the connection without any reply."""
        srv = remote.TCPServer(InlineCS())
        with mock.patch.object(remote, "handle_request", lambda cs, request: {"obj": object()}):
            raw = srv._process(b'{"id": 5, "op": "named", "name": "x"}')
        resp = json.loads(raw.decode("utf-8"))
        self.assertEqual(resp["id"], 5)
        self.assertIs(resp["ok"], False)


if __name__ == "__main__":
    unittest.main()
