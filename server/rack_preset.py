"""Rack presets (.adg) with chains, devices and macro mappings.

Live's API builds racks (Track.insert_device, RackDevice.insert_chain,
Chain.insert_device) but cannot map a macro to a parameter. A preset can: in
the Core Library racks of Live 12.4 the target parameter carries <KeyMidi>
with Channel 16 and NoteOrController = macro index, and its
<MidiControllerRange> is the range the macro sweeps. This module writes such a
preset into the User Library; load_device_by_name(category='user_library')
then puts it on a track.

Spec (all keys but name optional):

    {"name": "KICK", "kind": "instrument" | "audio",
     "macros": [{"name": "BISS", "value": 40}],          # value 0..127
     "chains": [{"name": "KOERPER", "volume_db": -9.0,
                 "volume_map": {"macro": 1, "min": -15, "max": -6},   # chain fader in dB
                 "devices": [{"device": "Roar",           # Core Library folder name
                              "params": {"Drive": 6.0},
                              "map": {"Drive": {"macro": 0, "min": 0, "max": 12}}}]}]}

Parameter keys are the names Live shows (get_device_params), translated to the
preset's XML paths through device_params.json, or XML tags and paths.
Values are what the preset stores: mostly the unit Live displays (Hz, dB, ms),
percentages as 0..1. A device is written with only the parameters the spec
names; Live fills the rest with its defaults when it loads the preset (measured
on Auto Filter and Saturator). "preset": "/abs/x.adv" starts from a saved
device preset instead.
"""
import copy
import gzip
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

CORE = Path("/Applications/Ableton Live 12 Suite.app/Contents/App-Resources/Core Library")
USER_LIBRARY = Path.home() / "Music" / "Ableton" / "User Library"

# shortcut: rack skeletons come from two Core Library racks of Live 12.4; if a
# Live update renames them, point these at any other rack of the same kind.
SKELETONS = {
    "audio": CORE / "Racks/Audio Effect Racks/Mixing & Mastering/Drums Boombox.adg",
    "instrument": CORE / "Racks/Instrument Racks/Strings/Synthetic Strings.adg",
}
KIND_DIRS = {
    "audio": "Presets/Audio Effects/Audio Effect Rack",
    "instrument": "Presets/Instruments/Instrument Rack",
}
# Subfolder of the kind folder that holds the generated racks; the environment
# variable is read on every call, so a client can set it per process.
PRESET_FOLDER_ENV = "ABLETON_LIVE_CLI_PRESET_FOLDER"
DEFAULT_PRESET_FOLDER = "live-cli"
MAX_MACROS = 16


def read_xml(path):
    with gzip.open(path, "rb") as f:
        return ET.fromstring(f.read())


def _val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    return repr(float(v)) if isinstance(v, float) else str(v)


def _leaf(parent, tag, value):
    el = ET.SubElement(parent, tag)
    el.set("Value", value)
    return el


def _param(device, key):
    """The parameter element at `key` ("Drive" anywhere in the device, or
    "SideChain/DryWet" as a path from the device), created when missing."""
    parts = key.split("/")
    if len(parts) == 1:
        found = next(device.iter(key), None)
        if found is not None:
            return found
    el = device
    for i, part in enumerate(parts):
        child = el.find(part)
        if child is None:
            child = ET.SubElement(el, part)
            if i == len(parts) - 1:
                _leaf(child, "LomId", "0")
        el = child
    return el


def xml_params(device):
    """Paths of a device element's automatable parameters in document order;
    Live lists its DeviceParameters in the same order (measured on Auto
    Filter and Saturator in Live 12.4.16)."""
    out = []

    def walk(el, prefix):
        for child in el:
            path = prefix + child.tag
            if child.find("Manual") is not None and child.find("AutomationTarget") is not None:
                out.append(path)
            else:
                walk(child, path + "/")

    walk(device, "")
    return out


PARAM_MAPS = Path(__file__).with_name("device_params.json")


def load_param_maps(path=PARAM_MAPS):
    """{device name: {"tag": xml tag, "params": [[live name, xml path], ...]}}"""
    if not Path(path).exists():
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _words(text):
    """Lowercase words of a Live name ('Left Inv') or an XML tag
    ('PhaseInvertL', 'Filter_Frequency')."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text.split("/")[-1])
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def _similarity(live_name, xml_path):
    a, b = _words(live_name), _words(xml_path)
    if not a or not b:
        return 0.0
    hits = sum(1 for w in a if any(x.startswith(w) or w.startswith(x) for x in b))
    return hits / max(len(a), len(b))


def align(live_names, paths):
    """Pair Live's parameter names with XML paths, keeping both orders. With
    equal counts the order alone decides (measured); otherwise XML-only
    parameters (hidden ones like Utility's MidSideBalance) are skipped where
    the names fit worst, earlier XML entries winning ties."""
    n, m = len(live_names), len(paths)
    if n == m:
        return [[a, b] for a, b in zip(live_names, paths)]
    if n > m:
        raise ValueError("Live lists %d parameters, the preset only %d" % (n, m))
    neg = float("-inf")
    best = [[0.0] * (m + 1)] + [[neg] * (m + 1) for _ in range(n)]
    for i in range(1, n + 1):
        for j in range(i, m + 1):
            take = best[i - 1][j - 1] + _similarity(live_names[i - 1], paths[j - 1])
            best[i][j] = take if take > best[i][j - 1] else best[i][j - 1]
    pairs, i, j = [], n, m
    while i:
        if best[i][j] == best[i][j - 1] and j > i:
            j -= 1
        else:
            pairs.append([live_names[i - 1], paths[j - 1]])
            i, j = i - 1, j - 1
    return pairs[::-1]


def param_map(live_names, device):
    """Pairs [live name, xml path] for one device."""
    return align(live_names, xml_params(device))


def core_device(name, core=CORE):
    """A full device element of a Live device from one of its Core Library
    presets: the reference for its tag and parameter paths."""
    for folder in sorted((core / "Devices").glob("*/%s" % name)):
        for adv in sorted(folder.rglob("*.adv")):
            return read_xml(adv)[0]
    raise ValueError("no Live device named %r in %s" % (name, core / "Devices"))


def _operator_paths():
    """Operator lists globals first and oscillators after, its XML the other
    way round, so the learned order map is wrong for it (measured: 'Ae Decay'
    landed on Operator.1/Envelope/DecayLevel). Names of oscillators A to D
    map to Operator.0 to Operator.3 directly."""
    out = {}
    for i, x in enumerate("ABCD"):
        o = "Operator.%d/" % i
        out.update({"Osc-%s On" % x: o + "IsOn", "%s Coarse" % x: o + "Tune/Coarse",
                    "%s Fine" % x: o + "Tune/Fine", "Osc-%s Level" % x: o + "Volume",
                    "Osc-%s Wave" % x: o + "WaveForm", "Osc-%s Feedb" % x: o + "Feedback",
                    "%se Attack" % x: o + "Envelope/AttackTime",
                    "%se Init" % x: o + "Envelope/AttackLevel",
                    "%se Decay" % x: o + "Envelope/DecayTime",
                    "%se Peak" % x: o + "Envelope/DecayLevel",
                    "%se Sustain" % x: o + "Envelope/SustainLevel",
                    "%se Release" % x: o + "Envelope/ReleaseTime"})
    return out


# Devices whose Live order differs from their XML: only these names resolve.
NAME_PATHS = {"Operator": _operator_paths()}


def resolve_key(name, key, reference, maps):
    """XML path for a spec key: a Live parameter name from the map, an XML
    path, or an XML tag of the device. Unknown keys raise, because Live drops
    unknown elements silently."""
    if name in NAME_PATHS:
        if key in NAME_PATHS[name]:
            return NAME_PATHS[name][key]
        if key in xml_params(reference):
            return key
        raise ValueError("%s: use an XML path or one of %s" % (name, ", ".join(NAME_PATHS[name])))
    for live_name, xml_path in (maps.get(name) or {}).get("params", []):
        if live_name == key:
            return xml_path
    paths = xml_params(reference)
    if key in paths:
        return key
    by_tag = [x for x in paths if x.split("/")[-1] == key]
    if by_tag:
        return by_tag[0]
    known = [n for n, _ in (maps.get(name) or {}).get("params", [])] or paths
    raise ValueError("%s has no parameter %r; known: %s" % (name, key, ", ".join(known)))


def _set_manual(param, value):
    manual = param.find("Manual")
    if manual is None:
        manual = ET.Element("Manual")
        before = [param.find(t) for t in ("LomId", "KeyMidi")]
        param.insert(max([list(param).index(b) + 1 for b in before if b is not None] or [0]), manual)
    manual.set("Value", _val(value))


def _map(param, macro, lo, hi):
    if not 0 <= macro < MAX_MACROS:
        raise ValueError("macro index %d out of range 0..%d" % (macro, MAX_MACROS - 1))
    old = param.find("KeyMidi")
    if old is not None:
        param.remove(old)
    km = ET.Element("KeyMidi")
    for tag, value in (("PersistentKeyString", ""), ("IsNote", "false"), ("Channel", "16"),
                       ("NoteOrController", str(macro)), ("LowerRangeNote", "-1"),
                       ("UpperRangeNote", "-1"), ("ControllerMapMode", "0")):
        _leaf(km, tag, value)
    lom = param.find("LomId")
    param.insert(1 if lom is not None else 0, km)
    if param.find("Manual") is None:
        _set_manual(param, lo)
    rng = param.find("MidiControllerRange")
    if rng is None:
        rng = ET.Element("MidiControllerRange")
        param.insert(list(param).index(param.find("Manual")) + 1, rng)
        ET.SubElement(rng, "Min")
        ET.SubElement(rng, "Max")
    rng.find("Min").set("Value", _val(float(lo)))
    rng.find("Max").set("Value", _val(float(hi)))


def build_device(spec, core=CORE, maps=None):
    """Device element for one chain entry of the spec."""
    maps = load_param_maps() if maps is None else maps
    name = spec.get("device")
    if spec.get("preset"):
        if Path(spec["preset"]).suffix.lower() != ".adv":
            raise ValueError("preset must be a device preset (.adv): %r" % spec["preset"])
        device = read_xml(spec["preset"])[0]
        reference = device
    else:
        reference = core_device(name, core)
        device = ET.Element(reference.tag)
    device.set("Id", "0")
    for key, value in (spec.get("params") or {}).items():
        _set_manual(_param(device, resolve_key(name, key, reference, maps)), value)
    for key, m in (spec.get("map") or {}).items():
        # min_db/max_db: targets stored as linear gain in the XML (Roar Drive)
        lo, hi = (_gain(m["min_db"]), _gain(m["max_db"])) if "min_db" in m else (m["min"], m["max"])
        _map(_param(device, resolve_key(name, key, reference, maps)), int(m["macro"]), lo, hi)
    return device


def _gain(db):
    """Linear gain of a chain fader for a level in dB."""
    return 10 ** (float(db) / 20)


def _clear(el):
    for child in list(el):
        el.remove(child)


def _blank_file_refs(el):
    for tag in ("RelativePath", "Path"):
        for ref in el.iter(tag):
            ref.set("Value", "")


def build(spec, core=CORE, skeletons=None, maps=None):
    """The rack preset for a spec, as an XML root element."""
    kind = spec.get("kind", "audio")
    skeletons = skeletons or SKELETONS
    if kind not in skeletons:
        raise ValueError("kind must be one of %s" % ", ".join(sorted(skeletons)))
    root = read_xml(skeletons[kind])
    preset = root[0]
    rack = preset.find("Device")[0]
    branches = preset.find("BranchPresets")
    branch_template = copy.deepcopy(branches[0])
    # The skeleton's own macro mappings (chain volume on macro 8) must not
    # reach the new chains.
    for holder in list(branch_template.iter()):
        for km in holder.findall("KeyMidi"):
            holder.remove(km)
    _clear(branches)
    _clear(preset.find("ReturnBranchPresets"))
    snapshots = rack.find("MacroVariations/MacroSnapshots")
    if snapshots is not None:
        _clear(snapshots)
    _blank_file_refs(preset.find("PresetRef"))
    last = rack.find("LastPresetRef")
    if last is not None:
        _clear(last)
        ET.SubElement(last, "Value")
    rack.find("UserName").set("Value", spec["name"])

    macros = spec.get("macros") or []
    if len(macros) > MAX_MACROS:
        raise ValueError("a rack has at most %d macros" % MAX_MACROS)
    for i in range(MAX_MACROS):
        m = macros[i] if i < len(macros) else {}
        value = float(m.get("value", 0))
        rack.find("MacroControls.%d/Manual" % i).set("Value", _val(value))
        rack.find("MacroDefaults.%d" % i).set("Value", _val(value))
        rack.find("MacroDisplayNames.%d" % i).set("Value", m.get("name", "Macro %d" % (i + 1)))
    rack.find("NumVisibleMacroControls").set("Value", str(max(len(macros), 1) if macros else 8))

    for ci, chain in enumerate(spec.get("chains") or []):
        branch = copy.deepcopy(branch_template)
        branch.set("Id", str(ci))
        branch.find("Name").set("Value", chain.get("name", "Chain %d" % (ci + 1)))
        presets = branch.find("DevicePresets")
        wrapper_template = copy.deepcopy(next(
            (p for p in presets if p.find("PresetRef/AbletonDefaultPresetRef") is not None),
            presets[0]))
        _clear(presets)
        for di, dev_spec in enumerate(chain.get("devices") or []):
            wrapper = copy.deepcopy(wrapper_template)
            wrapper.set("Id", str(di))
            holder = wrapper.find("Device")
            _clear(holder)
            device = build_device(dev_spec, core, maps)
            holder.append(device)
            ref = wrapper.find("PresetRef")
            _clear(ref)
            default = ET.SubElement(ref, "AbletonDefaultPresetRef", {"Id": "0"})
            file_ref = ET.SubElement(default, "FileRef")
            for tag, value in (("RelativePathType", "1"), ("RelativePath", ""), ("Path", ""),
                               ("Type", "2"), ("LivePackName", ""), ("LivePackId", ""),
                               ("OriginalFileSize", "0"), ("OriginalCrc", "0"),
                               ("SourceHint", "")):
                _leaf(file_ref, tag, value)
            ET.SubElement(default, "DeviceId", {"Name": device.tag})
            presets.append(wrapper)
        mixer = branch.find("MixerPreset/AbletonDevicePreset/Device")[0]
        mixer.find("Volume/Manual").set("Value", _val(_gain(chain.get("volume_db", 0.0))))
        mixer.find("Panorama/Manual").set("Value", _val(float(chain.get("pan", 0.0))))
        if chain.get("volume_map"):
            m = chain["volume_map"]
            _map(mixer.find("Volume"), int(m["macro"]), _gain(m["min"]), _gain(m["max"]))
        _blank_file_refs(branch)
        branches.append(branch)
    return root


def to_bytes(root):
    body = ET.tostring(root, encoding="unicode")
    return gzip.compress(('<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n").encode("utf-8"))


def preset_path(spec, user_library=USER_LIBRARY):
    """Target file of a spec; the name must be a plain file name."""
    name = str(spec["name"])
    if not re.fullmatch(r"[\w .()-]+", name) or name.strip(". ") != name.strip() or ".." in name:
        raise ValueError("rack name %r: letters, digits, space, . ( ) - only" % name)
    folder = os.environ.get(PRESET_FOLDER_ENV) or DEFAULT_PRESET_FOLDER
    if not re.fullmatch(r"[\w .()-]+", folder) or ".." in folder:
        raise ValueError("%s %r: letters, digits, space, . ( ) - only" % (PRESET_FOLDER_ENV, folder))
    return Path(user_library) / KIND_DIRS[spec.get("kind", "audio")] / folder / ("%s.adg" % name)


def write(spec, user_library=USER_LIBRARY, core=CORE, skeletons=None, maps=None):
    """Write the preset into the User Library; returns its path."""
    path = preset_path(spec, user_library)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(to_bytes(build(spec, core, skeletons, maps)))
    return path
