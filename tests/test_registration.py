"""MCP tool registration and the contract between the three layers.

    FastMCP tool  ->  AbletonBridge  ->  wire  ->  Remote Script (dispatch, resolver, named_ops)

Nothing here talks to Ableton or opens a network connection.
"""
import ast
import asyncio
import importlib
import json
import re
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import _support
from _support import Connector, FakeConn, InlineCS, remote_handler

from mcp.server.fastmcp import FastMCP

from TechnoMCP import named_ops
from server import bridge, tools_generic, tools_named

SERVER_DIR = Path(_support.ROOT) / "server"
MIN_TOOLS = 82  # 5 generic + 77 named


def decorated_tool_functions(path):
    """Names of functions carrying an `@mcp.tool()` decorator in a source file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for deco in node.decorator_list:
                target = deco.func if isinstance(deco, ast.Call) else deco
                if isinstance(target, ast.Attribute) and target.attr == "tool":
                    names.append(node.name)
    return names


def list_tools(mcp):
    return asyncio.run(mcp.list_tools())


class ServerImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.modules.pop("server.__main__", None)
        with mock.patch("socket.create_connection",
                        side_effect=AssertionError("importing the server must not connect to Live")):
            cls.main = importlib.import_module("server.__main__")
        cls.tools = list_tools(cls.main.mcp)

    def test_importing_the_server_registers_all_tools_without_connecting(self):
        self.assertGreaterEqual(len(self.tools), MIN_TOOLS)
        self.assertIsNone(self.main.bridge._sock)
        names = {t.name for t in self.tools}
        for expected in ("ping", "live_get", "live_set", "live_call", "live_info",
                         "get_song_status", "set_tempo", "set_send", "create_locator"):
            self.assertIn(expected, names)

    def test_no_tool_is_silently_dropped_or_left_undocumented(self):
        # FastMCP ignores a second tool with an already registered name, so a
        # copy-paste duplicate would vanish without any error.
        declared = (decorated_tool_functions(SERVER_DIR / "tools_generic.py")
                    + decorated_tool_functions(SERVER_DIR / "tools_named.py"))
        self.assertEqual(sorted(t.name for t in self.tools), sorted(declared))
        self.assertEqual(len(declared), len(set(declared)), "duplicate tool function names")
        undocumented = [t.name for t in self.tools if not (t.description or "").strip()]
        self.assertEqual(undocumented, [], "every tool needs a docstring: it is the MCP description")

    def test_every_named_tool_targets_an_existing_remote_op_and_vice_versa(self):
        source = (SERVER_DIR / "tools_named.py").read_text(encoding="utf-8")
        used = set(re.findall(r'\bnamed\(\s*"([a-z_0-9]+)"', source))
        ops = set(named_ops._OPS)
        self.assertEqual(sorted(used - ops), [], "tool calls an op the Remote Script does not know")
        self.assertEqual(sorted(ops - used), [], "Remote Script op that no MCP tool exposes")


class EndToEndContractTests(unittest.TestCase):
    """FastMCP tool call -> real bridge -> real Remote Script pipeline -> fake Live."""

    def setUp(self):
        self.cs = InlineCS()
        self.conn = FakeConn(handler=remote_handler(self.cs), chunk=64)
        connector = Connector(self.conn)
        patcher = mock.patch.object(bridge, "socket", types.SimpleNamespace(create_connection=connector))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(bridge, "time", types.SimpleNamespace(sleep=lambda s: None))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.live_bridge = bridge.AbletonBridge()
        self.addCleanup(self.live_bridge._close)
        self.mcp = FastMCP("test")
        tools_generic.register(self.mcp, self.live_bridge)
        tools_named.register(self.mcp, self.live_bridge)

    def call_tool(self, tool, /, **arguments):
        result = asyncio.run(self.mcp.call_tool(tool, arguments))
        content = result[0] if isinstance(result, tuple) else result
        text = content[0].text
        try:
            return json.loads(text)
        except ValueError:  # FastMCP renders a bare str result without JSON quoting
            return text

    def test_tool_arguments_arrive_as_the_parameters_the_remote_ops_read(self):
        song = self.cs.song()
        self.assertEqual(self.call_tool("live_get", path="song.tracks.1.name"), "BASS")
        self.assertEqual(self.call_tool("live_set", path="song.tempo", value=140)["value"], 140)
        self.assertEqual(song.tempo, 140)
        self.assertEqual(self.call_tool("set_tempo", bpm=133)["tempo"], 133.0)
        sent = self.call_tool("set_send", index=1, send_index=1, value=0.6)
        self.assertEqual((sent["index"], sent["send_index"], sent["value"]), (1, 1, 0.6))
        self.assertEqual(song.tracks[1].mixer_device.sends[1].value, 0.6)
        self.assertEqual(self.call_tool("rename_track", index=0, name="Kick 909")["name"], "Kick 909")
        self.assertEqual(song.tracks[0].name, "Kick 909")
        song.routing = None
        ref = self.call_tool("live_set", path="song.routing", value={"$ref": "song.tracks.2"})
        self.assertEqual(ref["value"], {"__lom__": "Track", "name": "HATS"})
        self.assertIs(song.routing, song.tracks[2])
        created = self.call_tool("live_call", path="song.create_midi_track", args=[-1])
        self.assertEqual(created["__lom__"], "Track")
        self.assertEqual(len(song.tracks), 4)
        self.assertEqual([r["op"] for r in self.conn.requests],
                         ["get", "set", "named", "named", "named", "set", "call"])

    def test_remote_errors_surface_as_error_and_trace_in_the_tool_result(self):
        result = self.call_tool("set_send", index=0, send_index=9, value=0.1)
        self.assertIn("send index 9 out of range", result["error"])
        self.assertIn("Traceback", result["trace"])
        self.assertEqual(self.call_tool("ping"), {"pong": True}, "connection stays usable after an error")


if __name__ == "__main__":
    unittest.main()
