"""Racks with mapped macros in a running Live: rack_preset writes the preset,
this module learns parameter names from Live, loads the preset and checks the
mappings. Every Live access goes through the bridge's generic and named ops.
"""
import json
import time

from . import rack_preset


class LiveError(RuntimeError):
    pass


def _ok(result):
    if isinstance(result, dict) and "error" in result:
        raise LiveError(result["error"])
    return result


def _track_count(bridge):
    return _ok(bridge.call("get", path="song.tracks", depth=0))["len"]


def _device_kind(name, core=rack_preset.CORE):
    for folder in sorted((core / "Devices").glob("*/%s" % name)):
        return folder.parent.name
    raise ValueError("no Live device named %r" % name)


def learn_device(bridge, name, core=rack_preset.CORE):
    """Insert the device on a temporary track, read Live's parameter names
    and pair them with the preset's XML paths."""
    kind = _device_kind(name, core)
    create = "song.create_audio_track" if kind == "Audio Effects" else "song.create_midi_track"
    _ok(bridge.call("call", path=create, args=[-1]))
    index = _track_count(bridge) - 1
    try:
        _ok(bridge.call("call", path="song.tracks.%d.insert_device" % index, args=[name, 0]))
        params = _ok(bridge.call("named", name="get_device_params",
                                 params={"index": index, "device_index": 0}))
    finally:
        bridge.call("call", path="song.delete_track", args=[index])
    names = [p["name"] for p in params["parameters"]]
    reference = rack_preset.core_device(name, core)
    return {"tag": reference.tag, "params": rack_preset.param_map(names, reference)}


def ensure_maps(bridge, device_names, path=rack_preset.PARAM_MAPS):
    """Parameter maps for these devices, learning missing ones from Live and
    storing them next to the generator."""
    maps = rack_preset.load_param_maps(path)
    missing = sorted({n for n in device_names if n and n not in maps})
    for name in missing:
        maps[name] = learn_device(bridge, name)
        path.write_text(json.dumps(maps, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
                        encoding="utf-8")
    return maps


def _browser_path(bridge, parts, wait=15.0):
    """LOM path of a User Library browser item, matched by exact names.
    Live indexes a new file a few seconds after it appears, so a missing
    name is looked up again until `wait` seconds have passed."""
    path = "app.browser.user_library"
    for part in parts:
        deadline = time.monotonic() + wait
        while True:
            children = _ok(bridge.call("get", path=path + ".children", depth=1))
            names = [c.get("name") for c in children]
            if part in names or time.monotonic() > deadline:
                break
            time.sleep(0.5)
        if part not in names:
            raise LiveError("browser has no %r under %s (has: %s)" % (part, path, ", ".join(map(str, names[:20]))))
        path += ".children.%d" % names.index(part)
    return path


def _devices(bridge, index):
    return _ok(bridge.call("named", name="list_devices", params={"index": index}))["devices"]


def load_preset(bridge, index, preset, replace=True):
    """Load a preset file from the User Library onto track `index`; with
    replace, a device of the same name on that track goes first."""
    name = preset.stem
    if replace:
        for d in reversed(_devices(bridge, index)):
            if d["name"] == name:
                _ok(bridge.call("named", name="delete_device",
                                params={"index": index, "device_index": d["index"]}))
    rel = preset.relative_to(rack_preset.USER_LIBRARY).parts
    item = _browser_path(bridge, rel)
    _ok(bridge.call("set", path="song.view.selected_track", value={"$ref": "song.tracks.%d" % index}))
    _ok(bridge.call("call", path="app.browser.load_item", args=[{"$ref": item}]))
    for d in reversed(_devices(bridge, index)):
        if d["name"] == name:
            return d
    raise LiveError("preset %s did not arrive on track %d" % (name, index))


def check(bridge, index, device, spec, maps):
    """Read back every parameter the spec names. Returns (values, failures):
    values as Live displays them, failures for mapped targets that Live does
    not report as macro-controlled (is_enabled False)."""
    values, failures = [], []
    for ci, chain in enumerate(spec.get("chains") or []):
        for di, dev in enumerate(chain.get("devices") or []):
            keys = list(dev.get("params") or {}) + list(dev.get("map") or {})
            if not keys:
                continue
            params = _ok(bridge.call("named", name="get_device_params", params={
                "index": index, "device_index": device["index"], "chain_path": [ci, di]}))
            by_name = {p["name"]: p for p in params["parameters"]}
            pairs = (maps.get(dev.get("device")) or {}).get("params", [])
            where = "%s/%s" % (chain.get("name"), dev.get("device"))
            for key in keys:
                live_name = next((n for n, x in pairs if key in (n, x, x.split("/")[-1])), key)
                p = by_name.get(live_name)
                if p is None:
                    failures.append("%s: %s not found in Live" % (where, key))
                    continue
                values.append("%s: %s = %s" % (where, live_name, p["display_value"]))
                if key in (dev.get("map") or {}) and p["is_enabled"]:
                    failures.append("%s: %s not macro-controlled" % (where, live_name))
    return values, failures


def build_rack(bridge, index, spec, replace=True):
    """Write the rack preset for `spec`, load it onto track `index` and check
    the macro mappings."""
    names = [d.get("device") for c in spec.get("chains") or [] for d in c.get("devices") or []
             if not d.get("preset")]
    maps = ensure_maps(bridge, names)
    path = rack_preset.write(spec, maps=maps)
    device = load_preset(bridge, index, path, replace=replace)
    chains = spec.get("chains") or []
    expected = sorted({int(m["macro"]) for c in chains for d in c.get("devices") or []
                       for m in (d.get("map") or {}).values()}
                      | {int(c["volume_map"]["macro"]) for c in chains if c.get("volume_map")})
    mapped = [i for i, v in enumerate(device.get("macros_mapped") or []) if v]
    values, failures = check(bridge, index, device, spec, maps)
    return {"preset": str(path), "track": index, "device_index": device["index"],
            "name": device["name"], "chains": [c["name"] for c in device.get("chains", [])],
            "macros_mapped": mapped, "macros_expected": expected,
            "values": values, "failures": failures}
