# Named convenience operations on top of the generic resolver.
# Each runs on Live's main thread (called from dispatch.handle_request).
# Live's API is available here: `import Live`.
import re

import Live

from .resolver import resolve


def dispatch(cs, song, name, params):
    fn = _OPS.get(name)
    if fn is None:
        raise ValueError("unknown named op: %r" % name)
    return fn(cs, song, params or {})


# --- helpers ---------------------------------------------------------------

def _track(song, index):
    tracks = list(song.tracks)
    if index < 0 or index >= len(tracks):
        raise IndexError("track index %d out of range (0..%d)" % (index, len(tracks) - 1))
    return tracks[index]


def _track_kind(t):
    if t.is_foldable:
        return "group"
    return "midi" if t.has_midi_input else "audio"


def _track_row(i, t):
    row = {
        "index": i,
        "name": t.name,
        "kind": _track_kind(t),
        "is_grouped": t.is_grouped,
        "color": t.color,
        "mute": t.mute,
        "solo": t.solo,
    }
    try:
        row["arm"] = t.arm
    except Exception:
        row["arm"] = None
    return row


def _clip_row(i, c):
    return {
        "index": i,
        "name": c.name,
        "start": c.start_time,
        "end": c.end_time,
        "is_midi": c.is_midi_clip,
        "muted": c.muted,
        "looping": c.looping,
        "color": c.color,
    }


def _beats_per_bar(song):
    return song.signature_numerator * 4.0 / song.signature_denominator


# --- transport / song ------------------------------------------------------

def _get_song_status(cs, song, p):
    return {
        "tempo": song.tempo,
        "is_playing": song.is_playing,
        "current_time": song.current_song_time,
        "signature": "%d/%d" % (song.signature_numerator, song.signature_denominator),
        "song_length": song.song_length,
        "loop": song.loop,
        "loop_start": song.loop_start,
        "loop_length": song.loop_length,
        "scale_name": getattr(song, "scale_name", None),
        "root_note": getattr(song, "root_note", None),
        "metronome": song.metronome,
        "track_count": len(list(song.tracks)),
        "return_track_count": len(list(song.return_tracks)),
        "scene_count": len(list(song.scenes)),
    }


def _set_tempo(cs, song, p):
    song.tempo = float(p["bpm"])
    return {"tempo": song.tempo}


def _play(cs, song, p):
    song.start_playing()
    return {"is_playing": song.is_playing}


def _stop(cs, song, p):
    song.stop_playing()
    return {"is_playing": song.is_playing}


def _continue(cs, song, p):
    song.continue_playing()
    return {"is_playing": song.is_playing}


def _stop_all_clips(cs, song, p):
    song.stop_all_clips()
    return {"stopped_all_clips": True}


def _set_loop(cs, song, p):
    if "start" in p:
        song.loop_start = float(p["start"])
    if "length" in p:
        song.loop_length = float(p["length"])
    if "enabled" in p:
        song.loop = bool(p["enabled"])
    return {"loop": song.loop, "loop_start": song.loop_start, "loop_length": song.loop_length}


def _set_time_signature(cs, song, p):
    song.signature_numerator = int(p["numerator"])
    song.signature_denominator = int(p["denominator"])
    return {"signature": "%d/%d" % (song.signature_numerator, song.signature_denominator)}


def _set_scale(cs, song, p):
    if "root_note" in p:
        song.root_note = int(p["root_note"])
    if "scale_name" in p:
        song.scale_name = str(p["scale_name"])
    return {"root_note": song.root_note, "scale_name": song.scale_name}


def _set_metronome(cs, song, p):
    song.metronome = bool(p["enabled"])
    return {"metronome": song.metronome}


def _jump_to(cs, song, p):
    song.current_song_time = float(p["time"])
    return {"current_time": song.current_song_time}


def _tap_tempo(cs, song, p):
    song.tap_tempo()
    return {"tempo": song.tempo}


# --- tracks ----------------------------------------------------------------

def _list_tracks(cs, song, p):
    return {
        "tracks": [_track_row(i, t) for i, t in enumerate(song.tracks)],
        "return_tracks": [
            {"index": i, "name": t.name, "color": t.color}
            for i, t in enumerate(song.return_tracks)
        ],
    }


def _find_track(cs, song, p):
    """Find a track by case-insensitive substring of its name."""
    q = str(p["name"]).lower()
    matches = [_track_row(i, t) for i, t in enumerate(song.tracks) if q in t.name.lower()]
    return {"query": p["name"], "matches": matches}


def _get_track(cs, song, p):
    i = int(p["index"])
    t = _track(song, i)
    row = _track_row(i, t)
    row["devices"] = [
        {"index": di, "name": d.name, "class_name": d.class_name}
        for di, d in enumerate(t.devices)
    ]
    md = t.mixer_device
    row["volume"] = md.volume.value
    row["panning"] = md.panning.value
    row["is_frozen"] = t.is_frozen
    row["can_be_frozen"] = t.can_be_frozen
    return row


def _create_midi_track(cs, song, p):
    song.create_midi_track(int(p.get("index", -1)))
    return {"created": "midi_track", "track_count": len(list(song.tracks))}


def _create_audio_track(cs, song, p):
    song.create_audio_track(int(p.get("index", -1)))
    return {"created": "audio_track", "track_count": len(list(song.tracks))}


def _create_return_track(cs, song, p):
    song.create_return_track()
    return {"created": "return_track", "return_track_count": len(list(song.return_tracks))}


def _delete_track(cs, song, p):
    song.delete_track(int(p["index"]))
    return {"deleted": p["index"], "track_count": len(list(song.tracks))}


def _duplicate_track(cs, song, p):
    song.duplicate_track(int(p["index"]))
    return {"duplicated": p["index"], "track_count": len(list(song.tracks))}


def _rename_track(cs, song, p):
    t = _track(song, int(p["index"]))
    t.name = str(p["name"])
    return {"index": p["index"], "name": t.name}


def _set_track_color(cs, song, p):
    t = _track(song, int(p["index"]))
    t.color = int(p["color"])
    return {"index": p["index"], "color": t.color}


def _set_track_fold(cs, song, p):
    t = _track(song, int(p["index"]))
    if not t.is_foldable:
        raise ValueError("track %d is not a group" % p["index"])
    t.fold_state = 1 if p["folded"] else 0
    return {"index": p["index"], "fold_state": t.fold_state}


def _set_track_state(cs, song, p):
    t = _track(song, int(p["index"]))
    changed = {}
    if "mute" in p:
        t.mute = bool(p["mute"])
        changed["mute"] = t.mute
    if "solo" in p:
        t.solo = bool(p["solo"])
        changed["solo"] = t.solo
    if "arm" in p:
        t.arm = bool(p["arm"])
        changed["arm"] = t.arm
    return {"index": p["index"], **changed}


def _freeze_track(cs, song, p):
    t = _track(song, int(p["index"]))
    if not t.can_be_frozen:
        raise ValueError("track %d cannot be frozen" % p["index"])
    t.freeze()
    return {"index": p["index"], "is_frozen": t.is_frozen}


def _unfreeze_track(cs, song, p):
    t = _track(song, int(p["index"]))
    t.unfreeze()
    return {"index": p["index"], "is_frozen": t.is_frozen}


# --- mixer -----------------------------------------------------------------

def _get_mixer(cs, song, p):
    t = _track(song, int(p["index"]))
    md = t.mixer_device
    return {
        "index": p["index"],
        "name": t.name,
        "volume": md.volume.value,
        "panning": md.panning.value,
        "mute": t.mute,
        "solo": t.solo,
        "sends": [
            {"index": si, "name": s.name, "value": s.value, "min": s.min, "max": s.max}
            for si, s in enumerate(md.sends)
        ],
    }


def _set_volume(cs, song, p):
    md = _track(song, int(p["index"])).mixer_device
    md.volume.value = float(p["value"])
    return {"index": p["index"], "volume": md.volume.value}


def _set_pan(cs, song, p):
    md = _track(song, int(p["index"])).mixer_device
    md.panning.value = float(p["value"])
    return {"index": p["index"], "panning": md.panning.value}


def _set_send(cs, song, p):
    md = _track(song, int(p["index"])).mixer_device
    sends = list(md.sends)
    si = int(p["send_index"])
    if si < 0 or si >= len(sends):
        raise IndexError("send index %d out of range (0..%d)" % (si, len(sends) - 1))
    sends[si].value = float(p["value"])
    return {"index": p["index"], "send_index": si, "name": sends[si].name, "value": sends[si].value}


# --- devices ---------------------------------------------------------------

def _device(song, p):
    """Device addressed by track `index`, `device_index` and an optional
    `chain_path` [chain, device, chain, device, ...] into nested racks, or
    by an LOM `path` (return and master tracks: 'song.return_tracks.0.devices.1')."""
    if p.get("path"):
        return resolve(None, song, str(p["path"]))[2]
    d = list(_track(song, int(p["index"])).devices)[int(p["device_index"])]
    path = [int(x) for x in (p.get("chain_path") or [])]
    if len(path) % 2:
        raise ValueError("chain_path needs pairs [chain, device, ...], got %r" % path)
    for ci, di in zip(path[0::2], path[1::2]):
        if not d.can_have_chains:
            raise ValueError("device %s has no chains" % d.name)
        d = list(list(d.chains)[ci].devices)[di]
    return d


def _container(song, p):
    """Track or rack chain that holds the addressed device: the last chain of
    `chain_path`, or the track when there is none."""
    path = [int(x) for x in (p.get("chain_path") or [])]
    if not path:
        return _track(song, int(p["index"]))
    rack = _device(song, dict(p, chain_path=path[:-2]))
    return list(rack.chains)[path[-2]]


def _device_row(di, d, depth=0):
    row = {
        "index": di,
        "name": d.name,
        "class_name": d.class_name,
        "type": d.type,
        "is_active": d.is_active,
    }
    if depth < 3 and getattr(d, "can_have_chains", False):
        row["chains"] = [
            {"index": ci, "name": c.name,
             "devices": [_device_row(i, x, depth + 1) for i, x in enumerate(c.devices)]}
            for ci, c in enumerate(d.chains)
        ]
        row["macros_mapped"] = list(getattr(d, "macros_mapped", []) or [])
    return row


def _list_devices(cs, song, p):
    t = _track(song, int(p["index"]))
    return {
        "index": p["index"],
        "devices": [_device_row(di, d) for di, d in enumerate(t.devices)],
    }


def _find_device(cs, song, p):
    """Find devices by case-insensitive substring of name or class_name across
    all tracks. Returns first match per track."""
    q = str(p["name"]).lower()
    matches = []
    for ti, t in enumerate(song.tracks):
        for di, d in enumerate(t.devices):
            if q in (d.name or "").lower() or q in (d.class_name or "").lower():
                matches.append({
                    "track": ti, "track_name": t.name,
                    "device": di, "name": d.name, "class_name": d.class_name,
                })
                break  # first hit per track
    return {"query": p["name"], "matches": matches}


def _get_device_params(cs, song, p):
    d = _device(song, p)
    return {
        "track": p["index"],
        "device": p["device_index"],
        "chain_path": p.get("chain_path") or [],
        "device_name": d.name,
        "parameters": [
            {
                "index": pi,
                "name": prm.name,
                "value": prm.value,
                "min": prm.min,
                "max": prm.max,
                "is_quantized": prm.is_quantized,
                "is_enabled": prm.is_enabled,
                "display_value": prm.str_for_value(prm.value) if hasattr(prm, "str_for_value") else None,
            }
            for pi, prm in enumerate(d.parameters)
        ],
    }


_UNITS = {"hz": ("hz", 1.0), "khz": ("hz", 1000.0), "ms": ("ms", 1.0), "s": ("ms", 1000.0),
          "db": ("db", 1.0), "%": ("%", 1.0), "st": ("st", 1.0), "ct": ("ct", 1.0),
          "\u00b0": ("deg", 1.0), "": ("", 1.0)}
_NOTES = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}


def _display_number(text):
    """(unit, number) of a Live display string: '4.00 kHz' -> ('hz', 4000),
    '-inf dB' -> ('db', -inf), '50L' -> ('pan', -50), 'C' -> ('pan', 0),
    '+7 st' -> ('st', 7), '180\u00b0' -> ('deg', 180), '10.0 : 1' -> ('ratio', 10),
    '1/16' -> ('', 0.0625), 'G3' -> ('note', 67) with C3 = 60.
    None when the string is not a number."""
    t = str(text).strip().replace("\u2212", "-")
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*([LR])$", t)
    if m:
        return ("pan", float(m.group(1)) * (-1 if m.group(2) == "L" else 1))
    if t == "C":
        return ("pan", 0.0)
    m = re.match(r"^(inf|\d+(?:\.\d+)?)\s*:\s*1$", t, re.I)
    if m:
        return ("ratio", float(m.group(1).lower()))
    m = re.match(r"^(\d+)\s*/\s*(\d+)$", t)
    if m:
        return ("", float(m.group(1)) / float(m.group(2)))
    m = re.match(r"^([a-g])(#|b)?(-?\d)$", t, re.I)
    if m:
        step = _NOTES[m.group(1).lower()] + {"#": 1, "b": -1}.get(m.group(2) or "", 0)
        return ("note", 12 * (int(m.group(3)) + 2) + step)
    m = re.match(r"^([-+]?inf|[-+]?\d+(?:\.\d+)?)\s*(khz|hz|ms|s|db|%|st|ct|\u00b0)?$", t, re.I)
    if not m:
        return None
    unit, factor = _UNITS[(m.group(2) or "").lower()]
    raw = m.group(1).lower().lstrip("+")
    number = float("-inf") if raw == "-inf" else float("inf") if raw == "inf" else float(raw)
    return (unit, number * factor)


def _value_for_display(prm, target):
    """Parameter value whose display string is `target`: an exact item for
    quantized parameters, else a bisection over the display numbers."""
    if prm.is_quantized:
        lo, hi = int(round(prm.min)), int(round(prm.max))
        want = str(target).strip().lower()
        for v in range(lo, hi + 1):
            if prm.str_for_value(float(v)).strip().lower() == want:
                return float(v)
        items = [prm.str_for_value(float(v)) for v in range(lo, hi + 1)]
        raise ValueError("%s has no item %r; items: %s" % (prm.name, target, ", ".join(items)))
    goal = _display_number(target)
    if goal is None:
        raise ValueError("cannot read %r as a number with unit" % (target,))
    f_lo, f_hi = (_display_number(prm.str_for_value(x)) for x in (prm.min, prm.max))
    if f_lo is None or f_hi is None or f_lo[0] != goal[0]:
        raise ValueError("%s shows %r..%r, not the unit of %r" % (
            prm.name, prm.str_for_value(prm.min), prm.str_for_value(prm.max), target))
    increasing = f_hi[1] >= f_lo[1]
    if not min(f_lo[1], f_hi[1]) <= goal[1] <= max(f_lo[1], f_hi[1]):
        raise ValueError("%s ranges %s..%s, %r is outside" % (
            prm.name, prm.str_for_value(prm.min), prm.str_for_value(prm.max), target))
    lo, hi = prm.min, prm.max
    for _ in range(60):
        mid = (lo + hi) / 2.0
        shown = _display_number(prm.str_for_value(mid))
        if shown is None:
            break
        if (shown[1] < goal[1]) == increasing:
            lo = mid
        else:
            hi = mid
    # Displays are rounded: of the two ends keep the one that reads closer.
    def miss(v):
        shown = _display_number(prm.str_for_value(v))
        return abs(shown[1] - goal[1]) if shown else float("inf")
    return min((hi, lo), key=miss)


def _apply_param(d, spec):
    """Set one parameter of device d from {name|index, value|display}."""
    params = list(d.parameters)
    if "param_index" in spec:
        prm = params[int(spec["param_index"])]
    else:
        name = str(spec["param_name"])
        prm = next((x for x in params if x.name == name), None)
        if prm is None:
            raise ValueError("no parameter named %r on device %s; has: %s" % (
                name, d.name, ", ".join(x.name for x in params)))
    if spec.get("display") is not None:
        prm.value = _value_for_display(prm, spec["display"])
    else:
        prm.value = float(spec["value"])
    return {"parameter": prm.name, "value": prm.value, "display": prm.str_for_value(prm.value)}


def _set_device_param(cs, song, p):
    d = _device(song, p)
    return dict(_apply_param(d, p), device=d.name)


def _set_display(cs, song, p):
    """Set any DeviceParameter at LOM `path` (mixer volume, sends, macros,
    return devices) by the text Live shows. With `control`, the parameter at
    that path is moved instead until `path` shows the text: a rack macro
    and the parameter it is mapped to."""
    target = resolve(cs, song, str(p["path"]))[2]
    if not p.get("control"):
        target.value = _value_for_display(target, p["display"])
        return {"path": p["path"], "display": target.str_for_value(target.value)}
    control = resolve(cs, song, str(p["control"]))[2]
    goal = _display_number(p["display"])
    if goal is None:
        raise ValueError("cannot read %r as a number with unit" % (p["display"],))

    def shown(v):
        control.value = v
        got = _display_number(target.str_for_value(target.value))
        if got is None:
            raise ValueError("%s shows %r" % (target.name, target.str_for_value(target.value)))
        return got[1]

    lo, hi = control.min, control.max
    increasing = shown(hi) >= shown(lo)
    for _ in range(50):
        mid = (lo + hi) / 2.0
        if (shown(mid) < goal[1]) == increasing:
            lo = mid
        else:
            hi = mid
    control.value = min((lo, hi), key=lambda v: abs(shown(v) - goal[1]))
    return {"path": p["path"], "display": target.str_for_value(target.value),
            "control": p["control"], "control_value": control.value}


def _set_device_params(cs, song, p):
    """Set several parameters of one device: params {name: display string or
    number}. Strings go through the display lookup, numbers are raw values."""
    d = _device(song, p)
    done = []
    for name, v in (p.get("params") or {}).items():
        key = "display" if isinstance(v, str) else "value"
        done.append(_apply_param(d, {"param_name": name, key: v}))
    return {"device": d.name, "set": done}


def _delete_device(cs, song, p):
    path = [int(x) for x in (p.get("chain_path") or [])]
    position = path[-1] if path else int(p["device_index"])
    _container(song, p).delete_device(position)
    return {"track": p["index"], "deleted_device": p["device_index"], "chain_path": path}


def _replace_simpler_sample(cs, song, p):
    """Replace a Simpler device's sample (Live 12.4+)."""
    d = _device(song, p)
    if not hasattr(d, "replace_sample"):
        raise ValueError("device %s does not support replace_sample (needs a Simpler in Live 12.4+)" % d.name)
    d.replace_sample(str(p["sample_path"]))
    return {"track": p["index"], "device": p["device_index"],
            "sample_path": p["sample_path"], "device_name": d.name}


# --- clips (arrangement) ---------------------------------------------------

def _list_clips(cs, song, p):
    t = _track(song, int(p["index"]))
    if t.is_foldable:
        return {"index": p["index"], "clips": [], "note": "group track has no clips"}
    return {
        "index": p["index"],
        "clips": [_clip_row(i, c) for i, c in enumerate(t.arrangement_clips)],
    }


def _create_midi_clip(cs, song, p):
    t = _track(song, int(p["index"]))
    clip = t.create_midi_clip(float(p["time"]), float(p["length"]))
    return {"track": p["index"], "clip": _clip_row(_clip_index(t, clip), clip)}


def _clip_index(track, clip):
    for i, c in enumerate(track.arrangement_clips):
        if c == clip:
            return i
    return -1


def _delete_clip(cs, song, p):
    t = _track(song, int(p["index"]))
    clips = list(t.arrangement_clips)
    ci = int(p["clip_index"])
    t.delete_clip(clips[ci])
    return {"track": p["index"], "deleted_clip": ci}


def _get_clip(cs, song, p):
    t = _track(song, int(p["index"]))
    c = list(t.arrangement_clips)[int(p["clip_index"])]
    return {
        "track": p["index"],
        "clip_index": p["clip_index"],
        "name": c.name,
        "start_time": c.start_time,
        "end_time": c.end_time,
        "length": c.length,
        "looping": c.looping,
        "loop_start": c.loop_start,
        "loop_end": c.loop_end,
        "start_marker": c.start_marker,
        "end_marker": c.end_marker,
        "is_midi": c.is_midi_clip,
        "muted": c.muted,
        "color": c.color,
    }


def _set_clip(cs, song, p):
    t = _track(song, int(p["index"]))
    c = list(t.arrangement_clips)[int(p["clip_index"])]
    fields = ("name", "looping", "loop_start", "loop_end",
              "start_marker", "end_marker", "muted", "color")
    changed = {}
    for f in fields:
        if f in p:
            setattr(c, f, p[f])
            changed[f] = getattr(c, f)
    return {"track": p["index"], "clip_index": p["clip_index"], **changed}


def _crop_clip(cs, song, p):
    """Trim a clip to its start/end markers (or loop if looped)."""
    t = _track(song, int(p["index"]))
    c = list(t.arrangement_clips)[int(p["clip_index"])]
    c.crop()
    return {"track": p["index"], "clip_index": p["clip_index"], "cropped": True}


def _duplicate_clip_to_arrangement(cs, song, p):
    """Copy an arrangement clip (clip_index) or a Session clip (scene) to a
    target time in the arrangement of the SAME track. Overwrites what lies
    there; clip envelopes do not come along (Live 12.4.16)."""
    t = _track(song, int(p["index"]))
    if p.get("scene") is not None:
        src = t.clip_slots[int(p["scene"])].clip
        if src is None:
            raise ValueError("clip slot %s is empty" % p["scene"])
    else:
        src = list(t.arrangement_clips)[int(p["clip_index"])]
    t.duplicate_clip_to_arrangement(src, float(p["dest_time"]))
    return dict(_where(p), dest_time=p["dest_time"],
                clip_count=len(list(t.arrangement_clips)))


# --- clip automation (envelopes inside arrangement clips) -----------------

def _automation_target(cs, song, p):
    """Clip by `scene` (Session slot) or `clip_index` (Arrangement), plus parameter.

    Measured in Live 12.4.16: envelopes can be created only in Session clips;
    duplicate_clip_to_arrangement does not carry them into the arrangement."""
    param = resolve(cs, song, p["param"])[2]
    return _clip(song, p), param


def _clip(song, p):
    """Clip by `scene` (Session slot) or `clip_index` (Arrangement)."""
    t = _track(song, int(p["index"]))
    if p.get("scene") is not None:
        c = t.clip_slots[int(p["scene"])].clip
        if c is None:
            raise ValueError("clip slot %s is empty" % p["scene"])
        return c
    return list(t.arrangement_clips)[int(p["clip_index"])]


def _where(p):
    if p.get("scene") is not None:
        return {"track": p["index"], "scene": p["scene"]}
    return {"track": p["index"], "clip_index": p["clip_index"]}


def _get_clip_automation(cs, song, p):
    """Sample a clip envelope every `step` beats (clip time, 0 = clip start)."""
    c, param = _automation_target(cs, song, p)
    out = dict(_where(p), param=param.name, min=param.min, max=param.max)
    env = c.automation_envelope(param)
    if env is None:
        return dict(out, envelope=False)
    step = float(p.get("step", 4.0))
    n = int(c.length / step) + 1
    return dict(out, envelope=True,
                # at a step boundary value_at_time answers the step before it
                values=[[i * step, env.value_at_time(i * step + 1e-3)] for i in range(n)])


def _set_clip_automation(cs, song, p):
    """Write a clip envelope through `points` [[beat, value], ...] (clip time).

    Between two points the value ramps linearly in steps of `step` beats; the
    last value holds for one step. Values outside the parameter range are
    refused before anything is written. One undo step for the whole write."""
    c, param = _automation_target(cs, song, p)
    pts = sorted((float(t), float(v)) for t, v in p["points"])
    if not pts:
        raise ValueError("points is empty")
    bad = [v for _, v in pts if not param.min <= v <= param.max]
    if bad:
        raise ValueError("values %s outside %s..%s of %s" % (bad, param.min, param.max, param.name))
    step = float(p.get("step", 0.25))
    if step <= 0:
        raise ValueError("step must be > 0")
    song.begin_undo_step()
    try:
        if p.get("clear", True) and c.automation_envelope(param) is not None:
            c.clear_envelope(param)
        env = c.automation_envelope(param)
        if env is None:
            if not c.is_session_clip:
                raise ValueError("Live creates envelopes only in Session clips (scene=...); "
                                 "arrangement automation is not reachable through the API")
            env = c.create_automation_envelope(param)
        steps = 0
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
            x = t0
            while x < t1 - 1e-9:
                seg = min(step, t1 - x)
                env.insert_step(x, seg, v0 + (v1 - v0) * (x - t0) / (t1 - t0))
                x += seg
                steps += 1
        env.insert_step(pts[-1][0], step, pts[-1][1])
    finally:
        song.end_undo_step()
    return dict(_where(p), param=param.name, points=len(pts), steps=steps + 1)


# --- arrangement automation by recording ----------------------------------
# Live's API cannot draw arrangement automation, but it records it like a
# hand on a knob: arrangement recording on, begin_gesture, change the value
# while the song plays (measured in Live 12.4.16).

def _interp(pts, x):
    if x <= pts[0][0]:
        return pts[0][1]
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if x <= t1:
            return v1 if t1 == t0 else v0 + (v1 - v0) * (x - t0) / (t1 - t0)
    return pts[-1][1]


def _record_automation(cs, song, p):
    """Record arrangement automation of one parameter through points
    [[song_beat, value], ...]: plays from `pre_roll` beats before the first
    point with arrangement recording on and sets the value on every Live tick
    from the song position; stops after the last point. Returns at once, the
    run lasts `seconds`. Overwrites that parameter's automation in the range.
    Armed tracks are disarmed for the run and armed again afterwards."""
    param = resolve(cs, song, p["param"])[2]
    pts = sorted((float(t), float(v)) for t, v in p["points"])
    if len(pts) < 2 or pts[-1][0] <= pts[0][0]:
        raise ValueError("need at least two points spanning some time")
    bad = [v for _, v in pts if not param.min <= v <= param.max]
    if bad:
        raise ValueError("values %s outside %s..%s of %s" % (bad, param.min, param.max, param.name))
    if song.is_playing:
        raise ValueError("song is playing: stop it first")
    if song.loop:
        raise ValueError("arrangement loop is on: switch it off first")
    # an armed track would record over its own clips: disarm, restore after
    armed = [t for t in song.tracks if t.can_be_armed and t.arm]
    for t in armed:
        t.arm = False
    still = [t.name for t in armed if t.arm]
    if still:
        for t in armed:
            t.arm = True
        raise ValueError("could not disarm: %s" % ", ".join(still))
    start, end = pts[0][0], pts[-1][0]
    pre = max(0.0, float(p.get("pre_roll", 4.0)))
    state = {"gesture": False, "seen_playing": False, "ticks": 0}

    def finish():
        if state["gesture"]:
            param.value = pts[-1][1]
            param.end_gesture()
            state["gesture"] = False
        song.record_mode = False
        song.stop_playing()
        for t in armed:
            t.arm = True

    def tick():
        try:
            state["ticks"] += 1
            if song.is_playing:
                state["seen_playing"] = True
            elif state["seen_playing"] or state["ticks"] > 50:
                finish()  # stopped by hand, or never started
                return
            pos = song.current_song_time
            if pos >= start and not state["gesture"]:
                param.begin_gesture()
                state["gesture"] = True
            if state["gesture"]:
                param.value = _interp(pts, pos)
            if pos > end:
                finish()
                return
            cs.schedule_message(1, tick)
        except Exception:
            finish()
            raise

    song.start_playing()
    song.current_song_time = max(0.0, start - pre)
    song.record_mode = True
    cs.schedule_message(1, tick)
    return {"param": param.name, "start": start, "end": end,
            "seconds": round((end - start + pre) * 60.0 / song.tempo, 1)}


def _fire_clip(cs, song, p):
    t = _track(song, int(p["index"]))
    c = list(t.arrangement_clips)[int(p["clip_index"])]
    c.fire()
    return {"track": p["index"], "clip_index": p["clip_index"], "fired": True}


def _stop_clip(cs, song, p):
    t = _track(song, int(p["index"]))
    c = list(t.arrangement_clips)[int(p["clip_index"])]
    c.stop()
    return {"track": p["index"], "clip_index": p["clip_index"], "stopped": True}


# --- midi notes ------------------------------------------------------------

def _get_notes(cs, song, p):
    c = _clip(song, p)
    from_time = float(p.get("from_time", 0.0))
    time_span = float(p.get("time_span", c.length))
    notes = c.get_notes_extended(0, 128, from_time, time_span)
    out = [
        {
            "id": n.note_id,
            "pitch": n.pitch,
            "time": n.start_time,
            "duration": n.duration,
            "velocity": n.velocity,
            "mute": n.mute,
            "probability": n.probability,
            "velocity_deviation": n.velocity_deviation,
        }
        for n in notes
    ]
    return dict(_where(p), count=len(out), notes=out)


def _add_notes(cs, song, p):
    c = _clip(song, p)
    specs = []
    for n in p["notes"]:
        specs.append(
            Live.Clip.MidiNoteSpecification(
                pitch=int(n["pitch"]),
                start_time=float(n["time"]),
                duration=float(n["duration"]),
                velocity=float(n.get("velocity", 100)),
                mute=bool(n.get("mute", False)),
                probability=float(n.get("probability", 1.0)),
                velocity_deviation=float(n.get("velocity_deviation", 0.0)),
            )
        )
    c.add_new_notes(tuple(specs))
    return dict(_where(p), added=len(specs))


def _remove_notes(cs, song, p):
    c = _clip(song, p)
    from_time = float(p.get("from_time", 0.0))
    time_span = float(p.get("time_span", c.length))
    from_pitch = int(p.get("from_pitch", 0))
    pitch_span = int(p.get("pitch_span", 128))
    c.remove_notes_extended(from_pitch, pitch_span, from_time, time_span)
    return dict(_where(p), removed_region=True)


# --- session clip slots ----------------------------------------------------
# Session = the grid of clip slots; track.clip_slots[scene_index].

def _get_clip_slot(cs, song, p):
    t = _track(song, int(p["index"]))
    slot = list(t.clip_slots)[int(p["scene"])]
    out = {"track": p["index"], "scene": p["scene"], "has_clip": slot.has_clip,
           "is_triggered": slot.is_triggered, "playing_status": slot.playing_status if hasattr(slot, "playing_status") else None}
    if slot.has_clip:
        out["clip"] = {"name": slot.clip.name, "length": slot.clip.length,
                       "is_midi": slot.clip.is_midi_clip, "color": slot.clip.color}
    return out


def _create_clip_in_slot(cs, song, p):
    t = _track(song, int(p["index"]))
    slot = list(t.clip_slots)[int(p["scene"])]
    if slot.has_clip:
        raise ValueError("clip slot already contains a clip")
    slot.create_clip(float(p["length"]))
    return {"track": p["index"], "scene": p["scene"], "created": True,
            "name": slot.clip.name if slot.has_clip else None}


def _delete_clip_in_slot(cs, song, p):
    t = _track(song, int(p["index"]))
    slot = list(t.clip_slots)[int(p["scene"])]
    slot.delete_clip()
    return {"track": p["index"], "scene": p["scene"], "deleted": True}


def _fire_clip_slot(cs, song, p):
    t = _track(song, int(p["index"]))
    slot = list(t.clip_slots)[int(p["scene"])]
    slot.fire()
    return {"track": p["index"], "scene": p["scene"], "fired": True}


def _stop_clip_slot(cs, song, p):
    t = _track(song, int(p["index"]))
    slot = list(t.clip_slots)[int(p["scene"])]
    slot.stop()
    return {"track": p["index"], "scene": p["scene"], "stopped": True}


# --- locators / cue points -------------------------------------------------
# IMPORTANT: Live's current_song_time setter only settles after the current
# main-thread task returns. So `create_locator`/`delete_locator` here toggle
# at the CURRENT playhead — the MCP tool layer composes the playhead-move
# and the toggle in two separate hops (see server/tools_named.py).

def _list_locators(cs, song, p):
    return {
        "locators": [
            {"index": i, "name": cp.name, "time": cp.time}
            for i, cp in enumerate(song.cue_points)
        ]
    }


def _create_locator(cs, song, p):
    """Toggle a cue at the CURRENT playhead. Live snaps cues to the bar grid.
    If a cue already exists on that bar, returns existing instead of toggling
    it off (non-destructive)."""
    t = song.current_song_time
    beats_per_bar = _beats_per_bar(song)
    snap = round(t / beats_per_bar) * beats_per_bar
    for i, cp in enumerate(song.cue_points):
        if abs(cp.time - snap) < 0.001:
            return {"created": False, "existing": True,
                    "index": i, "time": cp.time, "name": cp.name,
                    "note": "locator already exists on this bar"}
    before = set(round(cp.time, 6) for cp in song.cue_points)
    song.set_or_delete_cue()
    for i, cp in enumerate(song.cue_points):
        if round(cp.time, 6) not in before:
            if p.get("name"):
                cp.name = str(p["name"])
            return {"created": True, "index": i, "time": cp.time, "name": cp.name}
    return {"created": False, "note": "set_or_delete_cue produced no new cue"}


def _delete_locator(cs, song, p):
    """Toggle off the cue at the CURRENT playhead. Caller (MCP tool) sets the
    playhead to the target cue's time first."""
    target_time = float(p.get("time", song.current_song_time))
    before = set(round(cp.time, 6) for cp in song.cue_points)
    song.set_or_delete_cue()
    after = set(round(cp.time, 6) for cp in song.cue_points)
    removed = before - after
    return {"removed_times": sorted(removed), "deleted": len(removed) > 0}


def _rename_locator(cs, song, p):
    cp = list(song.cue_points)[int(p["index"])]
    cp.name = str(p["name"])
    return {"index": p["index"], "name": cp.name}


def _jump_to_locator(cs, song, p):
    cp = list(song.cue_points)[int(p["index"])]
    cp.jump()
    return {"index": p["index"], "time": cp.time}


# --- scenes ----------------------------------------------------------------

def _list_scenes(cs, song, p):
    return {
        "scenes": [
            {"index": i, "name": s.name, "tempo": s.tempo, "color": s.color,
             "is_empty": s.is_empty if hasattr(s, "is_empty") else None}
            for i, s in enumerate(song.scenes)
        ]
    }


def _create_scene(cs, song, p):
    song.create_scene(int(p.get("index", -1)))
    return {"created": "scene", "scene_count": len(list(song.scenes))}


def _delete_scene(cs, song, p):
    song.delete_scene(int(p["index"]))
    return {"deleted_scene": p["index"], "scene_count": len(list(song.scenes))}


def _duplicate_scene(cs, song, p):
    song.duplicate_scene(int(p["index"]))
    return {"duplicated_scene": p["index"], "scene_count": len(list(song.scenes))}


def _rename_scene(cs, song, p):
    s = list(song.scenes)[int(p["index"])]
    s.name = str(p["name"])
    return {"index": p["index"], "name": s.name}


def _set_scene_tempo(cs, song, p):
    s = list(song.scenes)[int(p["index"])]
    s.tempo = float(p["tempo"])
    return {"index": p["index"], "tempo": s.tempo}


def _set_scene_color(cs, song, p):
    s = list(song.scenes)[int(p["index"])]
    s.color = int(p["color"])
    return {"index": p["index"], "color": s.color}


def _fire_scene(cs, song, p):
    s = list(song.scenes)[int(p["index"])]
    s.fire()
    return {"index": p["index"], "fired": True}


# --- browser & device loading ---------------------------------------------

_BROWSER_CATEGORIES = (
    "instruments", "audio_effects", "midi_effects", "drums", "sounds",
    "samples", "plugins", "clips", "user_library", "user_folders",
    "current_project", "packs", "max_for_live",
)


def _browser_root(cs):
    return Live.Application.get_application().browser


def _browse(cs, song, p):
    cat = str(p.get("category", "audio_effects"))
    if cat not in _BROWSER_CATEGORIES:
        raise ValueError("unknown category %r; one of %s" % (cat, ", ".join(_BROWSER_CATEGORIES)))
    root = getattr(_browser_root(cs), cat)
    return {
        "category": cat,
        "root_name": root.name,
        "items": [
            {"name": c.name, "uri": getattr(c, "uri", None),
             "is_folder": c.is_folder, "is_loadable": c.is_loadable,
             "is_device": c.is_device}
            for c in root.children
        ],
    }


def _find_browser_item(root_item, query, max_depth=8):
    query = query.lower()
    found = [None]

    def walk(item, depth):
        if found[0] is not None or depth > max_depth:
            return
        try:
            kids = list(item.children)
        except Exception:
            return
        for c in kids:
            if found[0] is not None:
                return
            try:
                if query in (c.name or "").lower() and c.is_loadable:
                    found[0] = c
                    return
                if c.is_folder and not c.is_loadable:
                    walk(c, depth + 1)
            except Exception:
                continue

    walk(root_item, 0)
    return found[0]


def _browser_search(cs, song, p):
    query = str(p["query"]).lower()
    cat = str(p.get("category", "audio_effects"))
    max_results = int(p.get("max_results", 20))
    if cat not in _BROWSER_CATEGORIES:
        raise ValueError("unknown category %r" % cat)
    root = getattr(_browser_root(cs), cat)
    matches = []

    def walk(item, depth):
        if len(matches) >= max_results or depth > 8:
            return
        try:
            kids = list(item.children)
        except Exception:
            return
        for c in kids:
            if len(matches) >= max_results:
                return
            try:
                if query in (c.name or "").lower() and c.is_loadable:
                    matches.append({
                        "name": c.name, "uri": getattr(c, "uri", None),
                        "is_device": c.is_device,
                    })
                if c.is_folder and not c.is_loadable:
                    walk(c, depth + 1)
            except Exception:
                continue

    walk(root, 0)
    return {"query": p["query"], "category": cat, "matches": matches}


def _load_device_by_name(cs, song, p):
    """Find the first loadable browser item whose name contains the query
    (case-insensitive) in the given category, then load it onto the track."""
    track = _track(song, int(p["index"]))
    query = str(p["query"])
    cat = str(p.get("category", "audio_effects"))
    if cat not in _BROWSER_CATEGORIES:
        raise ValueError("unknown category %r" % cat)
    root = getattr(_browser_root(cs), cat)
    item = _find_browser_item(root, query)
    if item is None:
        raise ValueError("no loadable item matching %r in %r" % (query, cat))
    before = len(list(track.devices))
    song.view.selected_track = track
    _browser_root(cs).load_item(item)
    after = len(list(track.devices))
    return {
        "loaded": item.name,
        "uri": getattr(item, "uri", None),
        "track": p["index"],
        "track_name": track.name,
        "devices_before": before,
        "devices_after": after,
    }


# --- routing --------------------------------------------------------------

def _find_routing(items, name):
    """Exact-match-first (so 'KICK' beats 'KICK SC' when both exist),
    substring fallback."""
    nl = name.lower()
    for it in items:
        if (getattr(it, "display_name", "") or "").lower() == nl:
            return it
    for it in items:
        if nl in (getattr(it, "display_name", "") or "").lower():
            return it
    return None


def _set_device_sidechain(cs, song, p):
    """Set a device's sidechain input routing (Stock Compressor SC←Track).
    Uses CompressorDevice.input_routing_type / input_routing_channel
    (Live 11+). Source matched by display_name (exact-first); channel default
    'Post FX'."""
    track = _track(song, int(p["index"]))
    device = list(track.devices)[int(p["device_index"])]
    result = {"track": p["index"], "device": p["device_index"],
              "device_name": device.name}
    if "source" in p:
        types = list(device.available_input_routing_types)
        m = _find_routing(types, str(p["source"]))
        if m is None:
            names = [getattr(t, "display_name", str(t)) for t in types]
            raise ValueError("no routing source %r on device %s; available: %s"
                             % (p["source"], device.name, names))
        device.input_routing_type = m
        result["source"] = getattr(m, "display_name", str(m))
    if "channel" in p:
        chs = list(device.available_input_routing_channels)
        m = _find_routing(chs, str(p["channel"]))
        if m is None:
            names = [getattr(c, "display_name", str(c)) for c in chs]
            raise ValueError("no routing channel %r on device %s; available: %s"
                             % (p["channel"], device.name, names))
        device.input_routing_channel = m
        result["channel"] = getattr(m, "display_name", str(m))
    return result


def _set_input_routing(cs, song, p):
    """Set a track's input routing by routing-type display-name substring.
    Example: name='KICK' to route a track from the KICK track."""
    track = _track(song, int(p["index"]))
    types = list(track.available_input_routing_types)
    rt = _find_routing(types, str(p["name"]))
    if rt is None:
        names = [t.display_name for t in types]
        raise ValueError("no input routing type matching %r; available: %s" % (p["name"], names))
    track.input_routing_type = rt
    return {"index": p["index"], "input_routing_type": rt.display_name}


def _set_output_routing(cs, song, p):
    track = _track(song, int(p["index"]))
    types = list(track.available_output_routing_types)
    rt = _find_routing(types, str(p["name"]))
    if rt is None:
        names = [t.display_name for t in types]
        raise ValueError("no output routing type matching %r; available: %s" % (p["name"], names))
    track.output_routing_type = rt
    return {"index": p["index"], "output_routing_type": rt.display_name}


def _set_input_channel(cs, song, p):
    """Set input sub-routing (e.g. 'Post FX', 'Pre FX', 'Post Mixer')."""
    track = _track(song, int(p["index"]))
    channels = list(track.available_input_routing_channels)
    ch = _find_routing(channels, str(p["name"]))
    if ch is None:
        names = [c.display_name for c in channels]
        raise ValueError("no input channel matching %r; available: %s" % (p["name"], names))
    track.input_routing_channel = ch
    return {"index": p["index"], "input_routing_channel": ch.display_name}


def _set_monitor_state(cs, song, p):
    """0 = In, 1 = Auto, 2 = Off."""
    track = _track(song, int(p["index"]))
    state = int(p["state"])
    if state not in (0, 1, 2):
        raise ValueError("monitor state must be 0 (In), 1 (Auto), or 2 (Off)")
    track.current_monitoring_state = state
    return {"index": p["index"], "current_monitoring_state": state}


_OPS = {
    "get_song_status": _get_song_status,
    "set_tempo": _set_tempo,
    "play": _play,
    "stop": _stop,
    "continue_playing": _continue,
    "stop_all_clips": _stop_all_clips,
    "set_loop": _set_loop,
    "set_time_signature": _set_time_signature,
    "set_scale": _set_scale,
    "set_metronome": _set_metronome,
    "jump_to": _jump_to,
    "tap_tempo": _tap_tempo,
    # tracks
    "list_tracks": _list_tracks,
    "find_track": _find_track,
    "get_track": _get_track,
    "create_midi_track": _create_midi_track,
    "create_audio_track": _create_audio_track,
    "create_return_track": _create_return_track,
    "delete_track": _delete_track,
    "duplicate_track": _duplicate_track,
    "rename_track": _rename_track,
    "set_track_color": _set_track_color,
    "set_track_fold": _set_track_fold,
    "set_track_state": _set_track_state,
    "freeze_track": _freeze_track,
    "unfreeze_track": _unfreeze_track,
    # mixer
    "get_mixer": _get_mixer,
    "set_volume": _set_volume,
    "set_pan": _set_pan,
    "set_send": _set_send,
    # devices
    "list_devices": _list_devices,
    "find_device": _find_device,
    "get_device_params": _get_device_params,
    "set_device_param": _set_device_param,
    "set_device_params": _set_device_params,
    "set_display": _set_display,
    "delete_device": _delete_device,
    "replace_simpler_sample": _replace_simpler_sample,
    # arrangement clips
    "list_clips": _list_clips,
    "create_midi_clip": _create_midi_clip,
    "delete_clip": _delete_clip,
    "get_clip": _get_clip,
    "set_clip": _set_clip,
    "crop_clip": _crop_clip,
    "duplicate_clip_to_arrangement": _duplicate_clip_to_arrangement,
    "get_clip_automation": _get_clip_automation,
    "set_clip_automation": _set_clip_automation,
    "record_automation": _record_automation,
    "fire_clip": _fire_clip,
    "stop_clip": _stop_clip,
    # midi notes
    "get_notes": _get_notes,
    "add_notes": _add_notes,
    "remove_notes": _remove_notes,
    # session clip slots
    "get_clip_slot": _get_clip_slot,
    "create_clip_in_slot": _create_clip_in_slot,
    "delete_clip_in_slot": _delete_clip_in_slot,
    "fire_clip_slot": _fire_clip_slot,
    "stop_clip_slot": _stop_clip_slot,
    # locators / cue points
    "list_locators": _list_locators,
    "create_locator": _create_locator,
    "delete_locator": _delete_locator,
    "rename_locator": _rename_locator,
    "jump_to_locator": _jump_to_locator,
    # scenes
    "list_scenes": _list_scenes,
    "create_scene": _create_scene,
    "delete_scene": _delete_scene,
    "duplicate_scene": _duplicate_scene,
    "rename_scene": _rename_scene,
    "set_scene_tempo": _set_scene_tempo,
    "set_scene_color": _set_scene_color,
    "fire_scene": _fire_scene,
    # browser / device loading
    "browse": _browse,
    "browser_search": _browser_search,
    "load_device_by_name": _load_device_by_name,
    # routing
    "set_input_routing": _set_input_routing,
    "set_device_sidechain": _set_device_sidechain,
    "set_output_routing": _set_output_routing,
    "set_input_channel": _set_input_channel,
    "set_monitor_state": _set_monitor_state,
}
