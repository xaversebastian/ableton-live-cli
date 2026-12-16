"""Ableton Live from the shell, over the same TCP bridge as the MCP server.

    live ping
    live get song.tempo
    live set song.tempo 138
    live call song.create_midi_track -1
    live info song.tracks.0
    live op list_tracks
    live op set_volume index=3 volume=0.7
    live rack 2 tracks/x/racks/kick.json   # rack with mapped macros

Values are read as JSON where they parse ("138" -> 138, "true" -> True,
'{"$ref": "song.tracks.3"}' -> a Live object), otherwise kept as text.
`op` runs a named operation of the Remote Script (names as in the MCP tools).
Prints JSON; exit code 1 when Live answers with an error.
"""
import argparse
import json
import sys

from . import rack_live
from .bridge import AbletonBridge


def value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def keyvals(pairs):
    out = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep or not key:
            raise SystemExit("expected key=value, got %r" % pair)
        out[key] = value(raw)
    return out


def run(argv, bridge):
    p = argparse.ArgumentParser(prog="live", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ping")
    g = sub.add_parser("get")
    g.add_argument("path")
    g.add_argument("--depth", type=int, default=1)
    s = sub.add_parser("set")
    s.add_argument("path")
    s.add_argument("value", type=value)
    c = sub.add_parser("call")
    c.add_argument("path")
    c.add_argument("args", nargs="*", type=value)
    i = sub.add_parser("info")
    i.add_argument("path")
    o = sub.add_parser("op")
    o.add_argument("name")
    o.add_argument("params", nargs="*", metavar="key=value")
    r = sub.add_parser("rack", help="build a rack with mapped macros from a JSON spec")
    r.add_argument("index", type=int)
    r.add_argument("spec")
    r.add_argument("--keep", action="store_true", help="keep a device of the same name")
    a = p.parse_args(argv)

    if a.cmd == "ping":
        return bridge.call("ping")
    if a.cmd == "get":
        return bridge.call("get", path=a.path, depth=a.depth)
    if a.cmd == "set":
        return bridge.call("set", path=a.path, value=a.value)
    if a.cmd == "call":
        return bridge.call("call", path=a.path, args=a.args)
    if a.cmd == "info":
        return bridge.call("info", path=a.path)
    if a.cmd == "rack":
        with open(a.spec, encoding="utf-8") as f:
            spec = json.load(f)
        try:
            return rack_live.build_rack(bridge, a.index, spec, replace=not a.keep)
        except (rack_live.LiveError, ValueError, KeyError) as e:
            return {"error": "%s: %s" % (type(e).__name__, e)}
    return bridge.call("named", name=a.name, params=keyvals(a.params))


def main():
    result = run(sys.argv[1:], AbletonBridge())
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if isinstance(result, dict) and "error" in result else 0


if __name__ == "__main__":
    sys.exit(main())
