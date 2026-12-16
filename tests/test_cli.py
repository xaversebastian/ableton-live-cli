"""Shell CLI (server/cli.py): argument parsing onto bridge calls, no network."""
import unittest

import _support  # noqa: F401  (paths)

from server import cli


class FakeBridge:
    def __init__(self):
        self.calls = []

    def call(self, op, **kw):
        self.calls.append((op, kw))
        return {"ok": op}


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        bridge = FakeBridge()
        cli.run(list(argv), bridge)
        return bridge.calls[0]

    def test_commands_map_onto_bridge_ops_with_json_values(self):
        self.assertEqual(self.run_cli("ping"), ("ping", {}))
        self.assertEqual(self.run_cli("get", "song.tempo"), ("get", {"path": "song.tempo", "depth": 1}))
        self.assertEqual(self.run_cli("set", "song.tempo", "138"), ("set", {"path": "song.tempo", "value": 138}))
        self.assertEqual(self.run_cli("set", "song.tracks.0.name", "KICK"),
                         ("set", {"path": "song.tracks.0.name", "value": "KICK"}))
        self.assertEqual(self.run_cli("call", "song.create_midi_track", "-1"),
                         ("call", {"path": "song.create_midi_track", "args": [-1]}))
        ref = '{"$ref": "song.tracks.0.devices.0.parameters.1"}'
        self.assertEqual(self.run_cli("call", "x.automation_envelope", ref)[1]["args"],
                         [{"$ref": "song.tracks.0.devices.0.parameters.1"}])
        self.assertEqual(self.run_cli("op", "set_volume", "index=3", "volume=0.7", "name=A=B"),
                         ("named", {"name": "set_volume", "params": {"index": 3, "volume": 0.7, "name": "A=B"}}))

    def test_bad_key_value_stops_before_any_call(self):
        bridge = FakeBridge()
        with self.assertRaises(SystemExit):
            cli.run(["op", "set_volume", "index3"], bridge)
        self.assertEqual(bridge.calls, [])


if __name__ == "__main__":
    unittest.main()
