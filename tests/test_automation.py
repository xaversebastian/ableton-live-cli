"""Clip automation named ops against a fake clip/envelope (no Live)."""
import types
import unittest

import _support
from _support import InlineCS

from TechnoMCP import named_ops


class Envelope:
    def __init__(self):
        self.steps = []

    def insert_step(self, time, length, value):
        self.steps.append((time, length, value))

    def value_at_time(self, time):
        hits = [v for t, n, v in self.steps if t <= time < t + n]
        return hits[-1] if hits else None


class Clip:
    length = 8.0

    def __init__(self, session=True):
        self.is_session_clip = session
        self.envelopes = {}
        self.cleared = []

    def automation_envelope(self, param):
        return self.envelopes.get(id(param))

    def create_automation_envelope(self, param):
        self.envelopes[id(param)] = Envelope()
        return self.envelopes[id(param)]

    def clear_envelope(self, param):
        self.cleared.append(param.name)
        del self.envelopes[id(param)]


class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.cs = InlineCS()
        self.song = self.cs.song()
        self.undo = []
        self.song.begin_undo_step = lambda: self.undo.append("begin")
        self.song.end_undo_step = lambda: self.undo.append("end")
        self.clip = Clip()
        self.arr = Clip(session=False)
        self.song.tracks[0].clip_slots = [types.SimpleNamespace(clip=self.clip), types.SimpleNamespace(clip=None)]
        self.song.tracks[0].arrangement_clips = [self.arr]
        self.param = self.song.tracks[0].devices[0].parameters[0]  # Drive, 0..1
        self.path = "song.tracks.0.devices.0.parameters.0"

    def run_op(self, name, **p):
        p.setdefault("scene", 0)
        return named_ops.dispatch(self.cs, self.song, name, dict(index=0, param=self.path, **p))

    def test_ramp_is_written_as_steps_in_one_undo_step(self):
        out = self.run_op("set_clip_automation", points=[[4, 1.0], [0, 0.0]], step=1.0)
        env = self.clip.envelopes[id(self.param)]
        self.assertEqual(env.steps, [(0.0, 1.0, 0.0), (1.0, 1.0, 0.25), (2.0, 1.0, 0.5),
                                     (3.0, 1.0, 0.75), (4.0, 1.0, 1.0)])
        self.assertEqual(out["steps"], 5)
        self.assertEqual(self.undo, ["begin", "end"])
        read = self.run_op("get_clip_automation", step=2.0)
        self.assertTrue(read["envelope"])
        self.assertEqual(read["values"], [[0.0, 0.0], [2.0, 0.5], [4.0, 1.0], [6.0, None], [8.0, None]])

    def test_existing_envelope_is_replaced_unless_clear_is_false(self):
        self.run_op("set_clip_automation", points=[[0, 0.2]], step=1.0)
        self.run_op("set_clip_automation", points=[[2, 0.9]], step=1.0)
        self.assertEqual(self.clip.cleared, ["Drive"])
        self.assertEqual(self.clip.envelopes[id(self.param)].steps, [(2.0, 1.0, 0.9)])
        self.run_op("set_clip_automation", points=[[5, 0.1]], step=1.0, clear=False)
        self.assertEqual(len(self.clip.envelopes[id(self.param)].steps), 2)

    def test_bad_input_writes_nothing(self):
        for points, step, msg in (([[0, 1.5]], 0.25, "outside"), ([], 0.25, "empty"), ([[0, 0.5]], 0, "step")):
            with self.subTest(msg=msg):
                with self.assertRaisesRegex(ValueError, msg):
                    self.run_op("set_clip_automation", points=points, step=step)
        self.assertEqual(self.clip.envelopes, {})
        self.assertEqual(self.undo, [])
        self.assertFalse(self.run_op("get_clip_automation")["envelope"])

    def test_arrangement_clip_takes_only_an_existing_envelope(self):
        with self.assertRaisesRegex(ValueError, "only in Session clips"):
            self.run_op("set_clip_automation", scene=None, clip_index=0, points=[[0, 0.5]])
        self.assertEqual(self.undo, ["begin", "end"], "undo step is closed after an error")
        self.arr.envelopes[id(self.param)] = Envelope()
        out = self.run_op("set_clip_automation", scene=None, clip_index=0, points=[[0, 0.5]], clear=False)
        self.assertEqual(out["clip_index"], 0)
        self.assertEqual(self.arr.envelopes[id(self.param)].steps, [(0.0, 0.25, 0.5)])
        with self.assertRaisesRegex(ValueError, "empty"):
            self.run_op("set_clip_automation", scene=1, points=[[0, 0.5]])


class GestureParam(_support.Param):
    def __init__(self):
        super().__init__("Frequency", 0.5)
        self.log = []

    def begin_gesture(self):
        self.log.append("begin")

    def end_gesture(self):
        self.log.append("end")


class TickCS(InlineCS):
    """schedule_message queues; the test runs one Live tick at a time."""

    def __init__(self):
        super().__init__()
        self.queue = []

    def schedule_message(self, delay, fn):
        self.queue.append(fn)

    def tick(self):
        self.queue.pop(0)()


class RecordAutomationTests(unittest.TestCase):
    def setUp(self):
        self.cs = TickCS()
        s = self.song = self.cs.song()
        s.is_playing, s.loop, s.record_mode, s.current_song_time = False, False, False, 0.0
        s.start_playing = lambda: setattr(s, "is_playing", True)
        s.stop_playing = lambda: setattr(s, "is_playing", False)
        for t in s.tracks:
            t.can_be_armed, t.arm = True, False
        self.param = GestureParam()
        s.tracks[0].devices[0].parameters[0] = self.param
        self.path = "song.tracks.0.devices.0.parameters.0"

    def record(self, points, **p):
        return named_ops.dispatch(self.cs, self.song, "record_automation",
                                  dict(param=self.path, points=points, **p))

    def play_to(self, pos):
        self.song.current_song_time = pos
        self.cs.tick()

    def test_value_follows_song_position_between_gestures(self):
        out = self.record([[200, 0.9], [192, 0.1]])
        self.assertEqual((out["start"], out["end"], out["seconds"]), (192.0, 200.0, 5.6))  # 12 beats at 128 BPM
        self.assertEqual(self.song.current_song_time, 188.0)
        self.assertTrue(self.song.record_mode and self.song.is_playing)
        self.play_to(190.0)
        self.assertEqual(self.param.log, [])  # pre-roll: hands off
        self.play_to(192.0)
        self.play_to(196.0)
        self.assertAlmostEqual(self.param.value, 0.5)
        self.play_to(200.5)
        self.assertEqual(self.param.log, ["begin", "end"])
        self.assertEqual(self.param.value, 0.9)
        self.assertFalse(self.song.record_mode or self.song.is_playing)
        self.assertEqual(self.cs.queue, [], "no tick left after the run")

    def test_stopping_by_hand_ends_the_gesture_and_recording(self):
        self.record([[0, 0.2], [16, 0.8]])
        self.assertEqual(self.song.current_song_time, 0.0)  # pre-roll clipped at bar 1
        self.play_to(4.0)
        self.song.is_playing = False
        self.cs.tick()
        self.assertEqual(self.param.log, ["begin", "end"])
        self.assertFalse(self.song.record_mode)
        self.assertEqual(self.cs.queue, [])

    def test_refusals_touch_nothing(self):
        cases = [([[0, 0.5]], {}, "two points"), ([[0, 0.5], [4, 1.2]], {}, "outside")]
        for points, setup, msg in cases:
            with self.subTest(msg=msg), self.assertRaisesRegex(ValueError, msg):
                self.record(points)
        for attr, value, msg in (("is_playing", True, "playing"), ("loop", True, "loop")):
            setattr(self.song, attr, value)
            with self.subTest(msg=msg), self.assertRaisesRegex(ValueError, msg):
                self.record([[0, 0.2], [4, 0.8]])
            setattr(self.song, attr, False)
        self.assertFalse(self.song.record_mode)
        self.assertEqual((self.param.log, self.cs.queue), ([], []))

    def test_armed_tracks_are_disarmed_for_the_run_and_restored(self):
        self.song.tracks[1].arm = True
        self.record([[0, 0.2], [4, 0.8]])
        self.assertFalse(self.song.tracks[1].arm, "an armed track would record over its clips")
        self.play_to(5.0)
        self.assertTrue(self.song.tracks[1].arm)
        self.assertFalse(self.song.tracks[0].arm)


if __name__ == "__main__":
    unittest.main()
