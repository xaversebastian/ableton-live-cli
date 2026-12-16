"""Request routing and the main-thread hop (TechnoMCP/dispatch.py).

Live's API is not thread-safe, so every LOM access has to run on Live's main
thread. `MainThreadCS` from `_support` mimics that: scheduled tasks run on a
dedicated worker thread, and scheduling from that thread asserts.
"""
import threading
import unittest

import _support  # noqa: F401  (paths + Live stubs)
from _support import InlineCS, MainThreadCS

from TechnoMCP import dispatch
from TechnoMCP.dispatch import handle_request


class HungCS(InlineCS):
    """Live's main thread is busy: scheduled tasks are never run."""

    def schedule_message(self, delay, fn):
        pass


class MainThreadHopTests(unittest.TestCase):
    def setUp(self):
        self.cs = MainThreadCS()
        self.addCleanup(self.cs.close)

    def test_lom_access_happens_on_the_main_thread_not_the_caller(self):
        self.assertEqual(handle_request(self.cs, {"op": "get", "path": "song.tempo"}), 128.0)
        handle_request(self.cs, {"op": "set", "path": "song.tempo", "value": 130})
        handle_request(self.cs, {"op": "named", "name": "set_send",
                                 "params": {"index": 1, "send_index": 0, "value": 0.5}})
        self.assertEqual(len(self.cs.song_threads), 3)
        self.assertEqual(set(self.cs.song_threads), {self.cs.thread})
        self.assertIsNot(threading.current_thread(), self.cs.thread)
        self.assertEqual(self.cs._song.tracks[1].mixer_device.sends[0].value, 0.5)

    def test_call_made_from_the_main_thread_runs_inline_instead_of_deadlocking(self):
        def inner():
            return threading.current_thread()

        def outer():
            # nested request while already on the main thread; schedule_message
            # asserts there, and _run_on_main has to fall back to running inline
            return dispatch._run_on_main(self.cs, inner, timeout=0.5)

        ran_on = dispatch._run_on_main(self.cs, outer, timeout=2.0)
        self.assertIs(ran_on, self.cs.thread)


class FailureModeTests(unittest.TestCase):
    def test_hung_main_thread_times_out_but_ping_still_answers(self):
        cs = HungCS()
        self.assertEqual(handle_request(cs, {"op": "ping", "timeout": 0.05}), {"pong": True})
        with self.assertRaisesRegex(RuntimeError, "main-thread timeout after 0.05s"):
            handle_request(cs, {"op": "get", "path": "song.tempo", "timeout": 0.05})

    def test_errors_on_the_main_thread_reach_the_caller_with_message_and_trace(self):
        cs = InlineCS()
        cases = (
            ({"op": "get", "path": "song.no_such_prop"}, "no_such_prop"),
            ({"op": "get", "path": "song.tracks.9.name"}, "out of range"),
            ({"op": "explode"}, "unknown op: 'explode'"),
            ({"op": "named", "name": "no_such_op"}, "unknown named op: 'no_such_op'"),
            ({"op": "named", "name": "set_send",
              "params": {"index": 0, "send_index": 5, "value": 0.5}}, "send index 5 out of range (0..1)"),
            ({"op": "named", "name": "set_send",
              "params": {"index": 3, "send_index": 0, "value": 0.5}}, "track index 3 out of range"),
        )
        for request, message in cases:
            with self.subTest(request=request):
                with self.assertRaises(RuntimeError) as ctx:
                    handle_request(cs, request)
                self.assertIn(message, str(ctx.exception))
                self.assertIn("Traceback", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
