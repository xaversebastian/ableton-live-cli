"""Named convenience tools — thin wrappers over the Remote Script's named_ops.

Each call hops onto Live's main thread exactly once (unless explicitly composed
across hops, like the locator tools). For anything not covered here, fall back
to live_get / live_set / live_call / live_info.
"""


from . import rack_live


def register(mcp, bridge):
    def named(op, **params):
        return bridge.call("named", name=op, params=params)

    # --- transport / song --------------------------------------------------

    @mcp.tool()
    def get_song_status() -> object:
        """Compact status: tempo, playback, signature, scale, loop, counts."""
        return named("get_song_status")

    @mcp.tool()
    def set_tempo(bpm: float) -> object:
        """Set the song tempo in BPM."""
        return named("set_tempo", bpm=bpm)

    @mcp.tool()
    def play() -> object:
        """Start playback from the start."""
        return named("play")

    @mcp.tool()
    def stop() -> object:
        """Stop playback."""
        return named("stop")

    @mcp.tool()
    def continue_playing() -> object:
        """Continue playback from the current position."""
        return named("continue_playing")

    @mcp.tool()
    def stop_all_clips() -> object:
        """Stop all currently playing session clips."""
        return named("stop_all_clips")

    @mcp.tool()
    def set_loop(start: float | None = None, length: float | None = None,
                 enabled: bool | None = None) -> object:
        """Set the arrangement loop (start/length in beats) and/or enable it."""
        p = {}
        if start is not None:
            p["start"] = start
        if length is not None:
            p["length"] = length
        if enabled is not None:
            p["enabled"] = enabled
        return named("set_loop", **p)

    @mcp.tool()
    def set_time_signature(numerator: int, denominator: int) -> object:
        """Set the song time signature."""
        return named("set_time_signature", numerator=numerator, denominator=denominator)

    @mcp.tool()
    def set_scale(root_note: int | None = None, scale_name: str | None = None) -> object:
        """Set the global key/scale (Live 12). root_note 0-11 (0=C, 9=A);
        scale_name e.g. 'Major', 'Minor', 'Dorian'."""
        p = {}
        if root_note is not None:
            p["root_note"] = root_note
        if scale_name is not None:
            p["scale_name"] = scale_name
        return named("set_scale", **p)

    @mcp.tool()
    def set_metronome(enabled: bool) -> object:
        """Turn the metronome on or off."""
        return named("set_metronome", enabled=enabled)

    @mcp.tool()
    def jump_to(time: float) -> object:
        """Move the playhead to a position (in beats)."""
        return named("jump_to", time=time)

    @mcp.tool()
    def tap_tempo() -> object:
        """Tap tempo once."""
        return named("tap_tempo")

    # --- tracks ------------------------------------------------------------

    @mcp.tool()
    def list_tracks() -> object:
        """Compact table of all tracks (index, name, kind, group, color,
        mute/solo/arm) plus return tracks."""
        return named("list_tracks")

    @mcp.tool()
    def find_track(name: str) -> object:
        """Find tracks by case-insensitive substring of name."""
        return named("find_track", name=name)

    @mcp.tool()
    def get_track(index: int) -> object:
        """Detail for one track: state, mixer summary, device list, freeze state."""
        return named("get_track", index=index)

    @mcp.tool()
    def create_midi_track(index: int = -1) -> object:
        """Create a MIDI track at index (-1 = end)."""
        return named("create_midi_track", index=index)

    @mcp.tool()
    def create_audio_track(index: int = -1) -> object:
        """Create an audio track at index (-1 = end)."""
        return named("create_audio_track", index=index)

    @mcp.tool()
    def create_return_track() -> object:
        """Create a return track."""
        return named("create_return_track")

    @mcp.tool()
    def delete_track(index: int) -> object:
        """Delete the track at index."""
        return named("delete_track", index=index)

    @mcp.tool()
    def duplicate_track(index: int) -> object:
        """Duplicate the track at index."""
        return named("duplicate_track", index=index)

    @mcp.tool()
    def rename_track(index: int, name: str) -> object:
        """Rename the track at index."""
        return named("rename_track", index=index, name=name)

    @mcp.tool()
    def set_track_color(index: int, color: int) -> object:
        """Set a track color (RGB int, 0x00RRGGBB)."""
        return named("set_track_color", index=index, color=color)

    @mcp.tool()
    def set_track_fold(index: int, folded: bool) -> object:
        """Fold or unfold a group track."""
        return named("set_track_fold", index=index, folded=folded)

    @mcp.tool()
    def set_track_state(index: int, mute: bool | None = None,
                        solo: bool | None = None, arm: bool | None = None) -> object:
        """Set mute / solo / arm on a track (any subset)."""
        p = {"index": index}
        if mute is not None:
            p["mute"] = mute
        if solo is not None:
            p["solo"] = solo
        if arm is not None:
            p["arm"] = arm
        return named("set_track_state", **p)

    @mcp.tool()
    def freeze_track(index: int) -> object:
        """Freeze a track (renders MIDI to audio internally for CPU relief)."""
        return named("freeze_track", index=index)

    @mcp.tool()
    def unfreeze_track(index: int) -> object:
        """Unfreeze a previously frozen track."""
        return named("unfreeze_track", index=index)

    # --- mixer -------------------------------------------------------------

    @mcp.tool()
    def get_mixer(index: int) -> object:
        """Mixer state of a track: volume, panning, all sends (with names)."""
        return named("get_mixer", index=index)

    @mcp.tool()
    def set_volume(index: int, value: float) -> object:
        """Set track volume (0.0-1.0 linear; ~0.85 = 0 dB)."""
        return named("set_volume", index=index, value=value)

    @mcp.tool()
    def set_pan(index: int, value: float) -> object:
        """Set track panning (-1.0 left .. 1.0 right)."""
        return named("set_pan", index=index, value=value)

    @mcp.tool()
    def set_send(index: int, send_index: int, value: float) -> object:
        """Set a track send level (0.0-1.0). send_index 0=A, 1=B, ..."""
        return named("set_send", index=index, send_index=send_index, value=value)

    # --- devices -----------------------------------------------------------

    @mcp.tool()
    def list_devices(index: int) -> object:
        """List the device chain of a track; racks show their chains (three
        levels deep) and which macros are mapped."""
        return named("list_devices", index=index)

    @mcp.tool()
    def find_device(name: str) -> object:
        """Find devices across all tracks by substring of name or class_name."""
        return named("find_device", name=name)

    @mcp.tool()
    def get_device_params(index: int, device_index: int,
                          chain_path: list[int] | None = None) -> object:
        """List a device's parameters with value/min/max/display value and
        is_enabled (False when a rack macro controls it). chain_path
        [chain, device, ...] reaches into racks: device_index=0,
        chain_path=[1, 2] is device 2 of chain 1 of the rack at device 0."""
        return named("get_device_params", index=index, device_index=device_index,
                     chain_path=chain_path or [])

    @mcp.tool()
    def set_device_param(index: int, device_index: int, value: float | None = None,
                         param_index: int | None = None,
                         param_name: str | None = None,
                         chain_path: list[int] | None = None,
                         display: str | None = None) -> object:
        """Set a device parameter by index or by name; chain_path as in
        get_device_params. Either a raw value, or display: the text Live
        shows ('11 kHz', '-6 dB', '250 ms', '30 %', '20L', 'Low-pass'),
        found by bisection or item match."""
        p = {"index": index, "device_index": device_index, "chain_path": chain_path or []}
        if display is not None:
            p["display"] = display
        else:
            p["value"] = value
        if param_index is not None:
            p["param_index"] = param_index
        if param_name is not None:
            p["param_name"] = param_name
        return named("set_device_param", **p)

    @mcp.tool()
    def set_device_params(params: dict, index: int | None = None,
                          device_index: int | None = None,
                          chain_path: list[int] | None = None,
                          path: str | None = None) -> object:
        """Set several parameters of one device in one call: params maps a
        parameter name to the text Live shows ('11 kHz', 'On', 'Low-pass')
        or to a raw number. Address the device by track index, device_index
        and chain_path, or by an LOM path such as
        'song.return_tracks.0.devices.1'."""
        p = {"params": params, "chain_path": chain_path or []}
        if path:
            p["path"] = path
        else:
            p.update(index=index, device_index=device_index)
        return named("set_device_params", **p)

    @mcp.tool()
    def set_display(path: str, display: str, control: str | None = None) -> object:
        """Set any parameter at an LOM path by the text Live shows: mixer
        ('song.tracks.3.mixer_device.volume', '-6 dB'), sends, return
        devices. With control (a rack macro's path), the macro moves until
        the mapped parameter at path shows the text."""
        return named("set_display", path=path, display=display, control=control)

    @mcp.tool()
    def delete_device(index: int, device_index: int,
                      chain_path: list[int] | None = None) -> object:
        """Delete a device from a track's chain, or with chain_path the
        device inside a rack chain."""
        return named("delete_device", index=index, device_index=device_index,
                     chain_path=chain_path or [])

    @mcp.tool()
    def replace_simpler_sample(index: int, device_index: int, sample_path: str,
                               chain_path: list[int] | None = None) -> object:
        """Replace a Simpler device's sample with a file (Live 12.4+).
        sample_path must be an absolute filesystem path to a WAV/AIF/etc.
        chain_path reaches a Simpler inside a rack."""
        return named("replace_simpler_sample", index=index, device_index=device_index,
                     sample_path=sample_path, chain_path=chain_path or [])

    # --- clips (arrangement) ----------------------------------------------

    @mcp.tool()
    def list_clips(index: int) -> object:
        """List the arrangement clips of a track (start/end/midi/loop)."""
        return named("list_clips", index=index)

    @mcp.tool()
    def create_midi_clip(index: int, time: float, length: float) -> object:
        """Create a MIDI clip in the arrangement at `time` with `length` beats."""
        return named("create_midi_clip", index=index, time=time, length=length)

    @mcp.tool()
    def delete_clip(index: int, clip_index: int) -> object:
        """Delete an arrangement clip (clip_index from list_clips)."""
        return named("delete_clip", index=index, clip_index=clip_index)

    @mcp.tool()
    def get_clip(index: int, clip_index: int) -> object:
        """Full properties of one arrangement clip."""
        return named("get_clip", index=index, clip_index=clip_index)

    @mcp.tool()
    def set_clip(index: int, clip_index: int, name: str | None = None,
                 looping: bool | None = None, loop_start: float | None = None,
                 loop_end: float | None = None, start_marker: float | None = None,
                 end_marker: float | None = None, muted: bool | None = None,
                 color: int | None = None) -> object:
        """Set arrangement clip properties (any subset)."""
        p = {"index": index, "clip_index": clip_index}
        for k, v in (("name", name), ("looping", looping), ("loop_start", loop_start),
                     ("loop_end", loop_end), ("start_marker", start_marker),
                     ("end_marker", end_marker), ("muted", muted), ("color", color)):
            if v is not None:
                p[k] = v
        return named("set_clip", **p)

    @mcp.tool()
    def crop_clip(index: int, clip_index: int) -> object:
        """Trim a clip to its start/end markers (or loop if looped)."""
        return named("crop_clip", index=index, clip_index=clip_index)

    @mcp.tool()
    def duplicate_clip_to_arrangement(index: int, dest_time: float, clip_index: int | None = None,
                                      scene: int | None = None) -> object:
        """Copy a clip into the arrangement of the same track at dest_time
        (beats): an arrangement clip (clip_index) or a Session clip (scene =
        slot index), e.g. a loop sketched in Session. Overwrites what lies
        there; clip envelopes do not come along (Live 12.4.16)."""
        return named("duplicate_clip_to_arrangement", index=index, clip_index=clip_index,
                     scene=scene, dest_time=dest_time)

    @mcp.tool()
    def get_clip_automation(index: int, param: str, scene: int | None = None,
                            clip_index: int | None = None, step: float = 4.0) -> object:
        """Read a parameter envelope inside a Session clip (scene) or an
        arrangement clip (clip_index), sampled every `step` beats (clip time,
        0 = clip start). param is a full LOM path, e.g.
        'song.tracks.13.devices.1.parameters.4'."""
        return named("get_clip_automation", index=index, clip_index=clip_index, scene=scene,
                     param=param, step=step)

    @mcp.tool()
    def set_clip_automation(index: int, param: str, points: list, scene: int | None = None,
                            clip_index: int | None = None, step: float = 0.25,
                            clear: bool = True) -> object:
        """Write automation into a Session clip (scene = slot index): points
        [[beat, value], ...] in clip time (0 = clip start), values in the
        parameter's own range (see get_device_params min/max); linear ramps in
        `step`-beat steps; one undo step. Live 12.4 creates envelopes only in
        Session clips; arrangement automation (clip or track lane) is not
        reachable through the API and stays a job for the mouse."""
        return named("set_clip_automation", index=index, clip_index=clip_index, scene=scene,
                     param=param, points=points, step=step, clear=clear)

    @mcp.tool()
    def record_automation(param: str, points: list, pre_roll: float = 4.0) -> object:
        """Write ARRANGEMENT automation by recording it, like a hand on a knob:
        points [[song_beat, value], ...] (beat 0 = bar 1, values in the
        parameter's range), linear in between. Plays the section audibly from
        pre_roll beats before the first point with arrangement recording on,
        stops after the last point, overwrites that parameter's automation in
        the range. Returns at once; wait `seconds`, then automation_state of
        the parameter reads 1. Refuses while playing or with the arrangement
        loop on; armed tracks are disarmed for the run and re-armed after.
        param is a full LOM path."""
        return named("record_automation", param=param, points=points, pre_roll=pre_roll)

    @mcp.tool()
    def fire_clip(index: int, clip_index: int) -> object:
        """Fire (start) an arrangement clip."""
        return named("fire_clip", index=index, clip_index=clip_index)

    @mcp.tool()
    def stop_clip(index: int, clip_index: int) -> object:
        """Stop an arrangement clip."""
        return named("stop_clip", index=index, clip_index=clip_index)

    # --- midi notes --------------------------------------------------------

    @mcp.tool()
    def get_notes(index: int, clip_index: int | None = None, from_time: float = 0.0,
                  time_span: float | None = None, scene: int | None = None) -> object:
        """Read MIDI notes from an Arrangement clip (clip_index) or a Session
        clip (scene). Omit time_span for the whole clip."""
        p = {"index": index, "clip_index": clip_index, "scene": scene, "from_time": from_time}
        if time_span is not None:
            p["time_span"] = time_span
        return named("get_notes", **p)

    @mcp.tool()
    def add_notes(index: int, notes: list, clip_index: int | None = None,
                  scene: int | None = None) -> object:
        """Add MIDI notes to an Arrangement clip (clip_index) or a Session clip
        (scene). Each note: {pitch, time, duration, velocity?, mute?,
        probability? 0..1, velocity_deviation? -127..127} with time/duration
        in beats, pitch 0-127 (60=C3)."""
        return named("add_notes", index=index, clip_index=clip_index, scene=scene, notes=notes)

    @mcp.tool()
    def remove_notes(index: int, clip_index: int | None = None, from_time: float = 0.0,
                     time_span: float | None = None, from_pitch: int = 0,
                     pitch_span: int = 128, scene: int | None = None) -> object:
        """Remove MIDI notes in a time/pitch region of an Arrangement clip
        (clip_index) or a Session clip (scene). Omit time_span for all."""
        p = {"index": index, "clip_index": clip_index, "scene": scene, "from_time": from_time,
             "from_pitch": from_pitch, "pitch_span": pitch_span}
        if time_span is not None:
            p["time_span"] = time_span
        return named("remove_notes", **p)

    # --- session clip slots -----------------------------------------------

    @mcp.tool()
    def get_clip_slot(index: int, scene: int) -> object:
        """Get the session clip slot at (track, scene): has_clip, status, clip info."""
        return named("get_clip_slot", index=index, scene=scene)

    @mcp.tool()
    def create_clip_in_slot(index: int, scene: int, length: float) -> object:
        """Create an empty MIDI clip in a session clip slot (errors if occupied)."""
        return named("create_clip_in_slot", index=index, scene=scene, length=length)

    @mcp.tool()
    def delete_clip_in_slot(index: int, scene: int) -> object:
        """Delete the clip in a session clip slot."""
        return named("delete_clip_in_slot", index=index, scene=scene)

    @mcp.tool()
    def fire_clip_slot(index: int, scene: int) -> object:
        """Fire a session clip slot."""
        return named("fire_clip_slot", index=index, scene=scene)

    @mcp.tool()
    def stop_clip_slot(index: int, scene: int) -> object:
        """Stop a session clip slot."""
        return named("stop_clip_slot", index=index, scene=scene)

    # --- locators / cue points --------------------------------------------
    # These compose two main-thread hops because Live's current_song_time
    # setter does not settle within a single task.

    @mcp.tool()
    def list_locators() -> object:
        """List arrangement locators (cue points) with name and time."""
        return named("list_locators")

    @mcp.tool()
    def create_locator(time: float, name: str | None = None) -> object:
        """Create a locator at `time` (beats), optionally named. Snaps to the
        nearest bar. Non-destructive: returns existing if a locator is already
        on that bar."""
        bridge.call("set", path="song.current_song_time", value=time)
        p = {}
        if name is not None:
            p["name"] = name
        return named("create_locator", **p)

    @mcp.tool()
    def delete_locator(index: int) -> object:
        """Delete the locator at index (from list_locators)."""
        t = bridge.call("get", path="song.cue_points.%d.time" % index)
        if isinstance(t, dict) and "error" in t:
            return t
        bridge.call("set", path="song.current_song_time", value=t)
        return named("delete_locator", time=t)

    @mcp.tool()
    def rename_locator(index: int, name: str) -> object:
        """Rename the locator at index."""
        return named("rename_locator", index=index, name=name)

    @mcp.tool()
    def jump_to_locator(index: int) -> object:
        """Move the playhead to the locator at index."""
        return named("jump_to_locator", index=index)

    # --- scenes ------------------------------------------------------------

    @mcp.tool()
    def list_scenes() -> object:
        """List session scenes (name, tempo, color, is_empty)."""
        return named("list_scenes")

    @mcp.tool()
    def create_scene(index: int = -1) -> object:
        """Create a scene at index (-1 = end)."""
        return named("create_scene", index=index)

    @mcp.tool()
    def delete_scene(index: int) -> object:
        """Delete the scene at index."""
        return named("delete_scene", index=index)

    @mcp.tool()
    def duplicate_scene(index: int) -> object:
        """Duplicate the scene at index."""
        return named("duplicate_scene", index=index)

    @mcp.tool()
    def rename_scene(index: int, name: str) -> object:
        """Rename the scene at index."""
        return named("rename_scene", index=index, name=name)

    @mcp.tool()
    def set_scene_tempo(index: int, tempo: float) -> object:
        """Set a scene's tempo (used when the scene is fired)."""
        return named("set_scene_tempo", index=index, tempo=tempo)

    @mcp.tool()
    def set_scene_color(index: int, color: int) -> object:
        """Set a scene's color (RGB int, 0x00RRGGBB)."""
        return named("set_scene_color", index=index, color=color)

    @mcp.tool()
    def fire_scene(index: int) -> object:
        """Fire (launch) a scene."""
        return named("fire_scene", index=index)

    # --- browser / device loading ------------------------------------------

    @mcp.tool()
    def browse(category: str = "audio_effects") -> object:
        """List top-level items of a browser category. Categories: instruments,
        audio_effects, midi_effects, drums, sounds, samples, plugins, clips,
        user_library, user_folders, current_project, packs, max_for_live."""
        return named("browse", category=category)

    @mcp.tool()
    def browser_search(query: str, category: str = "audio_effects",
                       max_results: int = 20) -> object:
        """Recursive case-insensitive search in a browser category. Returns
        matches with name + uri."""
        return named("browser_search", query=query, category=category,
                     max_results=max_results)

    @mcp.tool()
    def load_device_by_name(index: int, query: str,
                            category: str = "audio_effects") -> object:
        """Search the browser for the first loadable item whose name contains
        the query and load it onto the given track. Default category is
        audio_effects; use 'instruments' for instruments etc."""
        return named("load_device_by_name", index=index, query=query, category=category)

    # --- racks -------------------------------------------------------------

    @mcp.tool()
    def build_rack(index: int, spec: dict, replace: bool = True) -> object:
        """Build an Audio Effect or Instrument Rack with chains, devices and
        macros mapped to parameters, and load it onto track `index`. Live's
        API cannot map macros; this writes a rack preset into the User Library
        (Presets/.../<preset folder>/<name>.adg, folder from
        $ABLETON_LIVE_CLI_PRESET_FOLDER, default live-cli) and loads it. spec:
        {"name": "KICK", "kind": "instrument"|"audio",
         "macros": [{"name": "BISS", "value": 40}],          # value 0..127
         "chains": [{"name": "BODY", "volume_db": -9, "pan": 0,
           "devices": [{"device": "Roar", "params": {"Drive": 6.0},
             "map": {"Drive": {"macro": 0, "min": 0, "max": 12}}}]}]}
        Parameter names as get_device_params shows them; values in the unit
        the preset stores (mostly the displayed unit, percent as 0..1).
        A device type used for the first time is inserted once on a temporary
        track to learn its parameter names. replace drops a device of the
        same name on the track first. Returns mapped vs expected macros and
        failures (mapped targets Live does not report as macro-controlled)."""
        try:
            return rack_live.build_rack(bridge, index, spec, replace=replace)
        except (rack_live.LiveError, ValueError, KeyError) as e:
            return {"error": "%s: %s" % (type(e).__name__, e)}

    # --- routing -----------------------------------------------------------

    @mcp.tool()
    def set_input_routing(index: int, name: str) -> object:
        """Set a track's input routing by routing-type display-name (exact-
        match-first, substring fallback). Example: name='KICK' routes a track
        from the KICK track signal (not 'KICK SC')."""
        return named("set_input_routing", index=index, name=name)

    @mcp.tool()
    def set_device_sidechain(index: int, device_index: int,
                             source: str | None = None,
                             channel: str = "Post FX") -> object:
        """Set a device's sidechain input routing (Stock Compressor only —
        Glue Compressor has no LOM sidechain routing). source = name of the
        source track (e.g. 'KICK'); channel = 'Post FX' / 'Pre FX' / 'Post
        Mixer'. Then enable SC via set_device_param param_name='S/C On'."""
        p = {"index": index, "device_index": device_index, "channel": channel}
        if source is not None:
            p["source"] = source
        return named("set_device_sidechain", **p)

    @mcp.tool()
    def set_output_routing(index: int, name: str) -> object:
        """Set a track's output routing by routing-type display-name substring."""
        return named("set_output_routing", index=index, name=name)

    @mcp.tool()
    def set_input_channel(index: int, name: str) -> object:
        """Set input sub-routing (e.g. 'Post FX', 'Pre FX', 'Post Mixer')."""
        return named("set_input_channel", index=index, name=name)

    @mcp.tool()
    def set_monitor_state(index: int, state: int) -> object:
        """Set track monitor state. 0 = In, 1 = Auto, 2 = Off."""
        return named("set_monitor_state", index=index, state=state)
