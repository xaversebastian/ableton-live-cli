"""MCP-side TCP client (server/bridge.py): reconnect, retries, request ids.

Most tests replace `socket.create_connection` with scripted fake connections;
two use real loopback sockets on 127.0.0.1 with an OS-assigned port (never the
production port 19845). Sleeps are patched out, so the suite stays fast.
"""
import json
import socket
import struct
import threading
import types
import unittest
from unittest import mock

import _support  # noqa: F401  (paths + Live stubs)
from _support import Connector, FakeConn, InlineCS, frame

from TechnoMCP import server as remote
from server import bridge
from server.bridge import AbletonBridge

PORT = 4321  # only ever passed to fakes


class BridgeTestCase(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.Mock()
        patcher = mock.patch.object(bridge, "time", types.SimpleNamespace(sleep=self.sleep))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.bridge = AbletonBridge(host="127.0.0.1", port=PORT)
        self.addCleanup(self.bridge._close)

    def connect_to(self, *script):
        """Route the bridge's connects to a script of FakeConn / exceptions."""
        connector = Connector(*script)
        patcher = mock.patch.object(
            bridge, "socket", types.SimpleNamespace(create_connection=connector))
        patcher.start()
        self.addCleanup(patcher.stop)
        return connector


class ResponseHandlingTests(BridgeTestCase):
    def test_call_returns_the_result_and_sends_op_over_one_reused_connection(self):
        conn = FakeConn(handler=lambda r: {"id": r["id"], "ok": True, "result": {"tempo": 128.0}})
        connector = self.connect_to(conn)
        self.assertEqual(self.bridge.call("get", path="song.tempo", depth=2), {"tempo": 128.0})
        self.assertEqual(self.bridge.call("get", path="song.tempo"), {"tempo": 128.0})
        self.assertEqual(conn.requests, [
            {"op": "get", "path": "song.tempo", "depth": 2, "id": 1},
            {"op": "get", "path": "song.tempo", "id": 2},
        ])
        self.assertEqual(connector.addresses, [("127.0.0.1", PORT)])  # connected once
        self.assertEqual(connector.timeouts, [5.0])  # connect timeout
        self.assertEqual(conn.timeout, 30.0)  # read timeout, so a hung Live cannot block forever

    def test_error_responses_become_error_dicts_with_optional_trace(self):
        def handler(request):
            if request["op"] == "boom":
                return {"id": request["id"], "ok": False, "error": "kaputt", "trace": "Traceback: ..."}
            if request["op"] == "silent":
                return {"id": request["id"], "ok": False}
            return {"id": request["id"], "ok": True}

        self.connect_to(FakeConn(handler=handler))
        self.assertEqual(self.bridge.call("boom"), {"error": "kaputt", "trace": "Traceback: ..."})
        self.assertEqual(self.bridge.call("silent"), {"error": "unknown error"})
        self.assertIsNone(self.bridge.call("void"))

    def test_request_ids_count_up_and_a_caller_supplied_id_never_reaches_the_wire(self):
        conn = FakeConn()
        self.connect_to(conn)
        payload = {"op": "ping", "id": 999}
        first = self.bridge.request(payload)
        second = self.bridge.request({"op": "ping"})
        self.assertEqual([first["id"], second["id"]], [1, 2])
        self.assertEqual([r["id"] for r in conn.requests], [1, 2])
        self.assertEqual(payload, {"op": "ping", "id": 999}, "caller's dict must not be mutated")

    def test_concurrent_callers_always_get_their_own_response(self):
        conn = FakeConn(yield_gil=True)  # tiny recv chunks + sleeps invite interleaving
        self.connect_to(conn)
        threads_n, per_thread = 8, 15
        failures = []

        def worker(n):
            for i in range(per_thread):
                marker = "t%d-%d" % (n, i)
                try:
                    out = self.bridge.call("echo", marker=marker)
                    if out["echo"]["marker"] != marker:
                        failures.append((marker, out))
                except Exception as e:  # noqa: BLE001 - any failure is a finding
                    failures.append((marker, repr(e)))

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(threads_n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertFalse(any(t.is_alive() for t in threads), "callers deadlocked")
        self.assertEqual(failures, [])
        total = threads_n * per_thread
        self.assertEqual(sorted(r["id"] for r in conn.requests), list(range(1, total + 1)))


class ReconnectTests(BridgeTestCase):
    def test_one_request_fails_while_live_is_gone_and_the_next_reconnects(self):
        refused = ConnectionRefusedError(61, "Connection refused")
        connector = self.connect_to(refused, refused, refused)

        failed = self.bridge.call("ping")
        self.assertEqual(list(failed), ["error"])
        self.assertIn("unreachable after 3 attempts", failed["error"])
        self.assertIn("Connection refused", failed["error"])
        self.assertIn(str(PORT), failed["error"])
        self.assertEqual(len(connector.addresses), 3)
        # bounded, growing backoff: a dead Live must not stall tool calls for long
        waits = [c.args[0] for c in self.sleep.call_args_list]
        self.assertEqual(waits, sorted(waits))
        self.assertLess(sum(waits), 3.0)

        # Live is back: no restart of anything, the very next request connects
        conn = FakeConn()
        connector.script.append(conn)
        recovered = self.bridge.call("ping")
        self.assertEqual(recovered["echo"]["op"], "ping")
        self.assertEqual(len(connector.addresses), 4)

    def test_dropped_connection_is_reconnected_inside_the_same_request(self):
        lost = FakeConn(handler=lambda r: b"")  # peer goes away without answering -> EOF
        good = FakeConn()
        connector = self.connect_to(lost, good)

        out = self.bridge.request({"op": "ping"})

        self.assertTrue(out["ok"])
        self.assertTrue(lost.closed, "the dead socket must be closed, not reused")
        self.assertEqual(len(connector.addresses), 2)
        self.assertEqual(self.sleep.call_args_list, [mock.call(0.3)])
        # Read-only ops are resent: the resend carries a fresh id and the same payload, so a
        # late answer to id 1 can never be taken for the answer to id 2.
        self.assertEqual([r["id"] for r in lost.requests], [1])
        self.assertEqual([r["id"] for r in good.requests], [2])
        self.assertEqual(out["id"], 2)

    def test_no_wait_after_the_final_failed_attempt(self):
        refused = ConnectionRefusedError(61, "Connection refused")
        self.connect_to(refused, refused, refused)

        self.bridge.call("ping")

        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [0.3, 0.6])

    def test_mutating_request_is_not_resent_when_the_answer_is_lost(self):
        lost = FakeConn(handler=lambda r: b"")  # request arrives, answer never does
        good = FakeConn()
        connector = self.connect_to(lost, good)

        out = self.bridge.call("named", name="create_midi_track", params={"index": -1})

        self.assertEqual(list(out), ["error"])
        self.assertIn("may or may not have applied", out["error"])
        self.assertIn("not sent again", out["error"])
        self.assertEqual(len(lost.requests), 1)
        self.assertEqual(good.requests, [], "a mutating request must never be sent twice")
        self.assertTrue(lost.closed)
        self.assertEqual(self.sleep.call_args_list, [])

        # the next request reconnects without any manual cleanup
        self.assertEqual(self.bridge.call("ping")["echo"]["op"], "ping")
        self.assertEqual(len(connector.addresses), 2)

    def test_mutating_request_is_retried_when_it_never_left_the_bridge(self):
        broken = FakeConn(fail_send=BrokenPipeError(32, "Broken pipe"))
        good = FakeConn()
        self.connect_to(broken, good)

        out = self.bridge.call("set", path="song.tempo", value=138)

        self.assertEqual(out["echo"]["value"], 138)
        self.assertEqual(broken.requests, [])
        self.assertEqual(len(good.requests), 1)

    def test_every_generic_op_is_classified_as_read_only_or_mutating(self):
        self.assertEqual(bridge.READ_ONLY_OPS, frozenset({"get", "info", "ping"}))

    def test_unusable_responses_count_as_failed_attempts_and_close_the_socket(self):
        cases = (
            ("invalid json", frame(b'{"id": 1, "ok": ')),
            ("invalid utf-8", frame(b'{"x": "\xff"}')),
            ("frame over 8 MiB", struct.pack(">I", 8 * 1024 * 1024 + 1)),
        )
        for label, raw in cases:
            with self.subTest(case=label):
                conns = [FakeConn(handler=lambda r, raw=raw: raw) for _ in range(3)]
                connector = self.connect_to(*conns)
                out = self.bridge.request({"op": "ping"})
                self.assertIs(out["ok"], False)
                self.assertIn("unreachable after 3 attempts", out["error"])
                self.assertTrue(all(c.closed for c in conns))
                self.assertEqual(connector.script, [])  # exactly three attempts, no more


class LoopbackTests(BridgeTestCase):
    """Real sockets on 127.0.0.1, port chosen by the OS."""

    def test_bridge_talks_to_the_real_remote_script_server(self):
        cs = InlineCS()
        with mock.patch.object(remote, "PORT", 0):
            server = remote.TCPServer(cs)
            server.start()
        self.addCleanup(server.stop)
        client = AbletonBridge(port=server._sock.getsockname()[1])
        self.addCleanup(client._close)

        self.assertEqual(client.call("ping"), {"pong": True})
        self.assertEqual(client.call("get", path="song.tracks.1.name"), "BASS")
        self.assertEqual(client.call("set", path="song.tempo", value=140),
                         {"set": "song.tempo", "value": 140})
        self.assertEqual(cs.song().tempo, 140)
        self.assertEqual(client.call("named", name="set_tempo", params={"bpm": 132}), {"tempo": 132.0})
        failed = client.call("get", path="song.no_such_prop")
        self.assertIn("no_such_prop", failed["error"])
        self.assertIn("Traceback", failed["trace"])
        self.assertEqual(client.call("ping"), {"pong": True}, "connection survives an error reply")

    def test_reconnects_over_a_real_socket_after_the_peer_drops_mid_request(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.settimeout(10)
        listener.bind(("127.0.0.1", 0))
        listener.listen(2)
        self.addCleanup(listener.close)
        accepted = []

        def serve():
            for attempt in range(2):
                conn, _ = listener.accept()
                conn.settimeout(10)
                accepted.append(conn)
                request = json.loads(remote.recv_frame(conn))
                if attempt == 0:
                    conn.close()  # Live restarts mid-request: request read, no answer
                    continue
                remote.send_frame(conn, json.dumps(
                    {"id": request["id"], "ok": True, "result": {"attempt": attempt}}).encode())

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        self.addCleanup(lambda: [c.close() for c in accepted])
        client = AbletonBridge(port=listener.getsockname()[1])
        self.addCleanup(client._close)

        out = client.request({"op": "ping"})

        thread.join(10)
        self.assertEqual(out, {"id": 2, "ok": True, "result": {"attempt": 1}})
        self.assertEqual(len(accepted), 2)


class StaleSocketTests(BridgeTestCase):
    """Live restarted while the bridge still holds the old connection."""

    def test_idle_connection_closed_by_live_is_replaced_before_a_mutating_request(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.settimeout(10)
        listener.bind(("127.0.0.1", 0))
        listener.listen(2)
        self.addCleanup(listener.close)
        first_closed = threading.Event()
        received = []

        def serve():
            for attempt in range(2):
                conn, _ = listener.accept()
                conn.settimeout(10)
                request = json.loads(remote.recv_frame(conn))
                received.append((attempt, request["op"]))
                remote.send_frame(conn, json.dumps(
                    {"id": request["id"], "ok": True, "result": {"attempt": attempt}}).encode())
                if attempt == 0:
                    conn.close()  # Live quits after answering
                    first_closed.set()
                else:
                    self.addCleanup(conn.close)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client = AbletonBridge(port=listener.getsockname()[1])
        self.addCleanup(client._close)

        self.assertEqual(client.call("ping"), {"attempt": 0})
        self.assertTrue(first_closed.wait(10))
        threading.Event().wait(0.05)  # let the FIN arrive

        out = client.call("named", name="create_midi_track", params={"index": -1})

        thread.join(10)
        self.assertEqual(out, {"attempt": 1})
        self.assertEqual(received, [(0, "ping"), (1, "named")], "sent exactly once, on the new connection")


if __name__ == "__main__":
    unittest.main()
