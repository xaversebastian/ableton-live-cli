"""Generic LOM resolver: dotted paths for get / set / call / info.

Runs against the fake object model from `_support` (plain Python objects and
lists); `Live` itself is stubbed, so no Ableton is involved.
"""
import json
import unittest
from unittest import mock

import _support
from _support import Application, InlineCS, Song

from TechnoMCP import resolver


class FloatOnly(_support.LiveObject):
    """Like many Live properties: the setter rejects ints with a TypeError."""

    def __init__(self):
        self.set_calls = []
        self._gain = 1.0

    @property
    def gain(self):
        return self._gain

    @gain.setter
    def gain(self, value):
        self.set_calls.append(value)
        if not isinstance(value, float):
            raise TypeError("expected float, got %s" % type(value).__name__)
        self._gain = value

    @property
    def locked(self):
        return 42

    @property
    def picky(self):
        return 0

    @picky.setter
    def picky(self, value):
        self.set_calls.append(value)
        raise ValueError("value out of range")


class DeadRef(_support.LiveObject):
    """Live raises RuntimeError on attributes of objects that were deleted."""

    index = 4

    @property
    def name(self):
        raise RuntimeError("Dead object")


class LongRepr(_support.LiveObject):
    visible = 1
    _hidden = 2

    def __repr__(self):
        return "<" + "x" * 2000 + ">"


class ResolverTestCase(unittest.TestCase):
    def setUp(self):
        self.cs = InlineCS()
        self.song = self.cs.song()
        self.song.strict = FloatOnly()
        self.song.dead = DeadRef()
        self.song.long = LongRepr()

    def get(self, path, depth=1):
        return resolver.op_get(self.cs, self.song, path, depth)


class PathWalkingTests(ResolverTestCase):
    def test_get_walks_attributes_and_numeric_indices(self):
        self.assertEqual(self.get("song.tempo"), 128.0)
        self.assertEqual(self.get("song.tracks.1.name"), "BASS")
        self.assertEqual(self.get("song.tracks.1.mixer_device.sends.0.value"), 0.3)
        self.assertEqual(self.get("song.tracks.0.devices.0.parameters.0.name"), "Drive")
        self.assertEqual(self.get("song.tracks.-1.name"), "HATS")  # negative index from the end

        parent, last, cur = resolver.resolve(self.cs, self.song, "song.tracks.1.name")
        self.assertIs(parent, self.song.tracks[1])
        self.assertEqual((last, cur), ("name", "BASS"))
        self.assertEqual(resolver.resolve(self.cs, self.song, "song"), (None, None, self.song))

    def test_roots_song_app_view_and_bad_paths(self):
        with mock.patch.object(_support._Application, "instance", Application()):
            self.assertEqual(resolver.op_call(self.cs, self.song, "app.get_major_version", []), 12)
        self.assertEqual(self.get("view.selected_track.name"), "BASS")
        for path, message in (("live.tempo", "unknown root"), ("", "empty path"), (".", "empty path")):
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError, message):
                    resolver.resolve(self.cs, self.song, path)

    def test_missing_attribute_index_out_of_range_and_non_indexable_raise(self):
        cases = (
            ("song.no_such_prop", AttributeError, "no_such_prop"),
            ("song.tracks.0.mixer_device.no_such", AttributeError, "no_such"),
            ("song.tracks.3.name", IndexError, "out of range"),
            ("song.tracks.-4.name", IndexError, "out of range"),
            ("song.tempo.0", ValueError, "cannot index into float"),
        )
        for path, exc, message in cases:
            with self.subTest(path=path):
                with self.assertRaisesRegex(exc, message):
                    self.get(path)


class UnderscoreSegmentTests(ResolverTestCase):
    """Segments starting with "_" would reach Python internals (`__class__`,
    `__globals__`) of Live's process; every entry point refuses them."""

    def test_dunder_and_private_segments_are_refused_everywhere(self):
        for path in ("song.__class__", "song.tracks.0.__init__", "song.__init__.__globals__",
                     "song._private", "song.tracks.__class__.__mro__"):
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError, "not allowed"):
                    self.get(path)
                with self.assertRaisesRegex(ValueError, "not allowed"):
                    resolver.op_info(self.cs, self.song, path)
                with self.assertRaisesRegex(ValueError, "not allowed"):
                    resolver.op_set(self.cs, self.song, path, 1)
                with self.assertRaisesRegex(ValueError, "not allowed"):
                    resolver.op_call(self.cs, self.song, path, [])

    def test_ref_arguments_are_checked_too(self):
        with self.assertRaisesRegex(ValueError, "not allowed"):
            resolver.op_set(self.cs, self.song, "song.tempo", {"$ref": "song.__class__"})
        with self.assertRaisesRegex(ValueError, "not allowed"):
            resolver.op_call(self.cs, self.song, "song.create_midi_track", [{"$ref": "song.tracks.0.__dict__"}])

    def test_attributes_are_read_only_on_live_objects(self):
        """Names without underscore (format, real, gi_frame, f_globals, co_*) on a
        plain Python value would reach internals; the walk stops at the value."""
        for path in ("song.name.format", "song.tempo.real", "song.tracks.0.name.format_map",
                     "song.tracks.0.name.upper", "song.tracks.append", "song.tracks.0.devices.copy",
                     "song.tempo.as_integer_ratio"):
            with self.subTest(path=path):
                self.song.name = "SET"
                with self.assertRaisesRegex(ValueError, "cannot (read|index)"):
                    self.get(path)
                with self.assertRaisesRegex(ValueError, "cannot (read|index)"):
                    resolver.op_call(self.cs, self.song, path, [])
                with self.assertRaisesRegex(ValueError, "cannot (read|index)"):
                    resolver.op_set(self.cs, self.song, path, 1)
        with self.assertRaisesRegex(ValueError, "cannot read"):
            resolver.op_set(self.cs, self.song, "song.tempo", {"$ref": "song.tempo.real"})

    def test_a_plain_function_or_dict_is_not_walked_into(self):
        self.song.helper = lambda: None
        self.song.table = {"a": 1}
        for path in ("song.helper.__code__", "song.helper.func_globals", "song.table.keys"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    self.get(path)

    def test_normal_paths_still_work(self):
        self.assertEqual(self.get("song.tempo"), 128.0)
        self.assertEqual(self.get("song.tracks.0.name"), "KICK")
        self.assertEqual(self.get("song.tracks.-1.name"), "HATS")
        self.assertEqual(self.get("song.grid.0.1"), 2)  # lists of lists stay indexable
        resolver.op_set(self.cs, self.song, "view.selected_track", {"$ref": "song.tracks.2"})
        self.assertIs(self.song.view.selected_track, self.song.tracks[2])


class SerializationTests(ResolverTestCase):
    def test_depth_controls_how_far_nested_collections_expand(self):
        self.song.pair = (1.5, "x")  # tuples (as Live returns them) become lists
        self.assertEqual(self.get("song.pair"), [1.5, "x"])
        self.assertEqual(self.get("song.tracks", depth=0), {"__list__": True, "len": 3})
        self.assertEqual(self.get("song.grid", depth=1), [{"__list__": True, "len": 2}, {"__list__": True, "len": 1}])
        self.assertEqual(self.get("song.grid", depth=2), [[1, 2], [3]])
        self.assertEqual(self.get("song.tracks.0.name", depth=0), "KICK")  # scalars ignore depth

    def test_lom_objects_collapse_to_json_safe_identity_stubs(self):
        tracks = self.get("song.tracks")
        self.assertEqual(tracks[0], {"__lom__": "Track", "name": "KICK"})
        self.assertEqual(self.get("song.view"), {"__lom__": "SongView"})
        # an unreadable attribute must not break the stub, only be left out
        self.assertEqual(self.get("song.dead"), {"__lom__": "DeadRef", "index": 4})
        json.dumps([tracks, self.get("song.view"), self.get("song.dead")])


class SetTests(ResolverTestCase):
    def test_set_writes_through_to_nested_property(self):
        path = "song.tracks.1.mixer_device.sends.0.value"
        result = resolver.op_set(self.cs, self.song, path, 0.75)
        self.assertEqual(result, {"set": path, "value": 0.75})
        self.assertEqual(self.song.tracks[1].mixer_device.sends[0].value, 0.75)
        self.assertEqual(self.song.tracks[0].mixer_device.sends[0].value, 0.1)  # neighbours untouched

    def test_set_retries_with_float_only_after_a_type_error(self):
        resolver.op_set(self.cs, self.song, "song.strict.gain", 3)
        self.assertEqual(self.song.strict.set_calls, [3, 3.0])
        self.assertIsInstance(self.song.strict.gain, float)

        self.song.tempo = 100.0
        resolver.op_set(self.cs, self.song, "song.tempo", 140)  # plain attribute accepts the int as is
        self.assertEqual(self.song.tempo, 140)

    def test_set_rejects_bad_targets_without_side_effects(self):
        cases = (
            ("song", ValueError, "cannot set a root object"),
            ("song.tracks.0", ValueError, "list index"),
            ("song.tracks.-1", ValueError, "list index"),
            ("song.not_a_property", AttributeError, "not_a_property"),
            ("song.strict.locked", AttributeError, ""),  # read-only property
            ("song.strict.picky", ValueError, "out of range"),  # not a TypeError: no float retry
        )
        for path, exc, message in cases:
            with self.subTest(path=path):
                with self.assertRaisesRegex(exc, message):
                    resolver.op_set(self.cs, self.song, path, 1)
        self.assertFalse(hasattr(self.song, "not_a_property"), "typos must not create attributes")
        self.assertEqual(self.song.strict.set_calls, [1], "ValueError must not trigger a retry")


class CallAndInfoTests(ResolverTestCase):
    def test_call_passes_args_and_serializes_the_result(self):
        result = resolver.op_call(self.cs, self.song, "song.create_midi_track", [1])
        self.assertEqual(result, {"__lom__": "Track", "name": "MIDI 4"})
        self.assertEqual(self.song.created, [1])
        self.assertEqual(self.song.tracks[1].name, "MIDI 4")  # inserted at the requested index

        resolver.op_call(self.cs, self.song, "song.create_midi_track", None)  # no args -> Live default
        self.assertEqual(self.song.created, [1, -1])

    def test_ref_arguments_resolve_to_lom_objects(self):
        self.song.pick = lambda obj, n: (obj, n)
        result = resolver.op_call(self.cs, self.song, "song.pick",
                                  [{"$ref": "song.tracks.0.devices.0.parameters.0"}, 2])
        self.assertEqual(result, [{"__lom__": "Param", "name": "Drive"}, 2])

        self.song.routing = None
        out = resolver.op_set(self.cs, self.song, "song.routing", {"$ref": "song.tracks.2"})
        self.assertIs(self.song.routing, self.song.tracks[2])
        self.assertEqual(out["value"], {"__lom__": "Track", "name": "HATS"})
        json.dumps(out)

        with self.assertRaisesRegex(IndexError, "out of range"):
            resolver.op_set(self.cs, self.song, "song.routing", {"$ref": "song.tracks.9"})
        self.assertIs(self.song.routing, self.song.tracks[2], "a bad ref must not write")
        # a dict with other keys stays a plain value
        resolver.op_set(self.cs, self.song, "song.routing", {"$ref": "song", "x": 1})
        self.assertEqual(self.song.routing, {"$ref": "song", "x": 1})

    def test_call_errors_are_raised_not_swallowed(self):
        cases = (
            ("song.tempo", [], ValueError, "not callable"),
            ("song.tracks.0", [], ValueError, "not callable"),
            ("song.no_such_method", [], AttributeError, "no_such_method"),
            ("song.create_midi_track", [1, 2, 3], TypeError, "positional"),
        )
        for path, args, exc, message in cases:
            with self.subTest(path=path):
                with self.assertRaisesRegex(exc, message):
                    resolver.op_call(self.cs, self.song, path, args)

    def test_info_lists_sorted_public_members_and_truncates_repr(self):
        info = resolver.op_info(self.cs, self.song, "song.tracks.0")
        self.assertEqual(info["type"], "Track")
        self.assertEqual(info["members"], sorted(info["members"]))
        self.assertTrue({"name", "mixer_device", "devices"} <= set(info["members"]))
        self.assertFalse([m for m in info["members"] if m.startswith("_")])

        long_info = resolver.op_info(self.cs, self.song, "song.long")
        self.assertEqual(long_info["members"], ["visible"])
        self.assertEqual(len(long_info["repr"]), 500)


if __name__ == "__main__":
    unittest.main()
