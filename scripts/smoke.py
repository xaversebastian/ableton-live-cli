"""End-to-end smoke test — talks to the TechnoMCP Remote Script via the bridge.

Run with Ableton open and the TechnoMCP control surface enabled:
    uv run python scripts/smoke.py

Safe on a real set: all writes are no-ops, self-cleaning (a scratch track and
scratch scene created and deleted), or the intended A-minor scale change. No
existing track, clip, or note is modified.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from server.bridge import AbletonBridge  # noqa: E402


def main():
    b = AbletonBridge()
    results = []

    def named(op, **params):
        return b.call("named", name=op, params=params)

    def check(label, fn, ok_pred=None):
        try:
            r = fn()
            err = isinstance(r, dict) and "error" in r
            ok = ok_pred(r) if ok_pred is not None else (not err)
            results.append(ok)
            print("%-5s %-32s %s" % ("PASS" if ok else "FAIL", label, repr(r)[:128]))
            return r
        except Exception as e:
            results.append(False)
            print("%-5s %-32s EXC %s" % ("FAIL", label, e))
            return None

    print("== generic bridge ==")
    check("ping", lambda: b.call("ping"),
          lambda r: r.get("pong") is True)
    check("live_get song.tempo", lambda: b.call("get", path="song.tempo"),
          lambda r: isinstance(r, (int, float)))
    check("live_info song.tracks.0", lambda: b.call("info", path="song.tracks.0"),
          lambda r: "members" in r)
    check("set read-only -> error", lambda: b.call("set", path="song.song_length", value=1),
          lambda r: "error" in r)

    print("== transport / song ==")
    check("get_song_status", lambda: named("get_song_status"),
          lambda r: "tempo" in r and "track_count" in r)
    check("set_scale A minor",
          lambda: named("set_scale", root_note=9, scale_name="Minor"),
          lambda r: r.get("root_note") == 9 and r.get("scale_name") == "Minor")

    print("== tracks / mixer / clips / notes (scratch track) ==")
    base_count = named("get_song_status").get("track_count", 0)

    check("list_tracks", lambda: named("list_tracks"),
          lambda r: isinstance(r.get("tracks"), list))
    check("create_midi_track", lambda: named("create_midi_track", index=-1),
          lambda r: r.get("track_count") == base_count + 1)
    scratch = base_count

    check("rename scratch",
          lambda: named("rename_track", index=scratch, name="SMOKE_SCRATCH"),
          lambda r: r.get("name") == "SMOKE_SCRATCH")
    check("find_track SMOKE", lambda: named("find_track", name="SMOKE"),
          lambda r: any(m.get("index") == scratch for m in r.get("matches", [])))
    check("set_send on scratch",
          lambda: named("set_send", index=scratch, send_index=0, value=0.25),
          lambda r: abs(r.get("value", 0) - 0.25) < 0.01)
    check("get_mixer scratch", lambda: named("get_mixer", index=scratch),
          lambda r: len(r.get("sends", [])) >= 1)
    check("create_midi_clip",
          lambda: named("create_midi_clip", index=scratch, time=0, length=4),
          lambda r: "clip" in r)
    check("add_notes",
          lambda: named("add_notes", index=scratch, clip_index=0,
                        notes=[{"pitch": 60, "time": 0, "duration": 1, "velocity": 100},
                               {"pitch": 64, "time": 1, "duration": 1, "velocity": 90}]),
          lambda r: r.get("added") == 2)
    check("get_notes", lambda: named("get_notes", index=scratch, clip_index=0),
          lambda r: r.get("count") == 2)
    check("list_clips", lambda: named("list_clips", index=scratch),
          lambda r: len(r.get("clips", [])) == 1)
    check("list_devices scratch", lambda: named("list_devices", index=scratch),
          lambda r: "devices" in r)
    check("find_device Arpeggiator",
          lambda: named("find_device", name="arpeg"),
          lambda r: isinstance(r.get("matches"), list))
    check("crop_clip",
          lambda: named("crop_clip", index=scratch, clip_index=0),
          lambda r: r.get("cropped") is True)
    check("duplicate_clip_to_arrangement",
          lambda: named("duplicate_clip_to_arrangement",
                        index=scratch, clip_index=0, dest_time=8.0),
          lambda r: r.get("clip_count") == 2)

    print("== session clip slot on scratch track ==")
    check("get_clip_slot (empty)",
          lambda: named("get_clip_slot", index=scratch, scene=0),
          lambda r: r.get("has_clip") is False)
    check("create_clip_in_slot",
          lambda: named("create_clip_in_slot", index=scratch, scene=0, length=2),
          lambda r: r.get("created") is True)
    check("get_clip_slot (filled)",
          lambda: named("get_clip_slot", index=scratch, scene=0),
          lambda r: r.get("has_clip") is True)
    check("delete_clip_in_slot",
          lambda: named("delete_clip_in_slot", index=scratch, scene=0),
          lambda r: r.get("deleted") is True)

    check("delete scratch track",
          lambda: named("delete_track", index=scratch),
          lambda r: r.get("track_count") == base_count)

    print("== scenes (self-cleaning) ==")
    base_scenes = named("get_song_status").get("scene_count", 0)
    check("create_scene at end",
          lambda: named("create_scene", index=-1),
          lambda r: r.get("scene_count") == base_scenes + 1)
    scene_idx = base_scenes
    check("rename_scene",
          lambda: named("rename_scene", index=scene_idx, name="SMOKE_SCENE"),
          lambda r: r.get("name") == "SMOKE_SCENE")
    check("set_scene_tempo 140",
          lambda: named("set_scene_tempo", index=scene_idx, tempo=140.0),
          lambda r: abs(r.get("tempo", 0) - 140.0) < 0.01)
    check("set_scene_color (snaps to palette)",
          lambda: named("set_scene_color", index=scene_idx, color=0xCC3366),
          lambda r: isinstance(r.get("color"), int) and r["color"] > 0)
    check("delete_scene",
          lambda: named("delete_scene", index=scene_idx),
          lambda r: r.get("scene_count") == base_scenes)

    print("== locators via two-hop MCP composition (self-cleaning) ==")
    times = [l["time"] for l in named("list_locators").get("locators", [])]
    test_time = float(int(max(times)) + 8) if times else 8.0
    # MCP-tool composition: set playhead first, then named create_locator
    b.call("set", path="song.current_song_time", value=test_time)
    check("create_locator (2-hop)",
          lambda: named("create_locator", name="SMOKE_LOC"),
          lambda r: r.get("created") is True and abs(r.get("time", -1) - test_time) < 4.0)
    after = named("list_locators")
    loc_idx = next((l["index"] for l in after.get("locators", [])
                    if l.get("name") == "SMOKE_LOC"), None)
    if loc_idx is not None:
        cp_t = b.call("get", path="song.cue_points.%d.time" % loc_idx)
        b.call("set", path="song.current_song_time", value=cp_t)
        check("delete_locator (2-hop)",
              lambda: named("delete_locator", time=cp_t),
              lambda r: r.get("deleted") is True)
    else:
        results.append(False)
        print("FAIL  delete_locator                   SMOKE_LOC not found")

    check("ping after all (alive)", lambda: b.call("ping"),
          lambda r: r.get("pong") is True)

    passed, total = sum(results), len(results)
    print("\n== %d/%d passed ==" % (passed, total))
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
