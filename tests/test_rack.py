"""Racks: preset generator, name alignment, display values, chain paths.

No Live and no Ableton installation: a tiny rack skeleton and a fake Core
Library are written into a temporary folder.
"""
import gzip
import os
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import _support  # noqa: F401  (stubs Live before TechnoMCP imports)

from TechnoMCP import named_ops
from server import rack_preset as rp


def gz(path, xml):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(xml.encode("utf-8")))


def param(tag, value):
    return ('<%s><LomId Value="0" /><Manual Value="%s" /><AutomationTarget Id="0" />'
            '</%s>' % (tag, value, tag))


def skeleton():
    macros = "".join(
        '<MacroControls.%d><LomId Value="0" /><Manual Value="0" /></MacroControls.%d>'
        '<MacroDefaults.%d Value="0" /><MacroDisplayNames.%d Value="Macro %d" />'
        % (i, i, i, i, i + 1) for i in range(16))
    return (
        '<Ableton><GroupDevicePreset>'
        '<Device><AudioEffectGroupDevice Id="0"><LastPresetRef><Value><X /></Value></LastPresetRef>'
        '<UserName Value="" /><NumVisibleMacroControls Value="8" />' + macros +
        '<MacroVariations><MacroSnapshots><MacroSnapshot Id="0" /></MacroSnapshots></MacroVariations>'
        '</AudioEffectGroupDevice></Device>'
        '<PresetRef><FilePresetRef><FileRef><RelativePath Value="x" /><Path Value="y" />'
        '</FileRef></FilePresetRef></PresetRef>'
        '<BranchPresets><AudioEffectBranchPreset Id="0"><Name Value="Wet" />'
        '<DevicePresets><AbletonDevicePreset Id="0"><Device><Eq8 /></Device>'
        '<PresetRef><AbletonDefaultPresetRef Id="0" /></PresetRef></AbletonDevicePreset></DevicePresets>'
        '<MixerPreset><AbletonDevicePreset><Device><AudioBranchMixerDevice>'
        '<Volume><LomId Value="0" /><KeyMidi><NoteOrController Value="7" /></KeyMidi><Manual Value="1" />'
        '<MidiControllerRange><Min Value="0.0003" />'
        '<Max Value="1.99" /></MidiControllerRange></Volume><Panorama><Manual Value="0" /></Panorama>'
        '</AudioBranchMixerDevice></Device></AbletonDevicePreset></MixerPreset>'
        '</AudioEffectBranchPreset></BranchPresets><ReturnBranchPresets><X /></ReturnBranchPresets>'
        '</GroupDevicePreset></Ableton>')


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.core = self.root / "core"
        gz(self.core / "Devices/Audio Effects/Saturator/Any.adv",
           "<Ableton><Saturator>%s%s%s<SideChain>%s</SideChain></Saturator></Ableton>"
           % (param("On", "true"), param("PreDrive", "0"), param("PostDrive", "0"),
              param("DryWet", "1")))
        gz(self.root / "skel.adg", skeleton())
        self.skeletons = {"audio": self.root / "skel.adg"}
        self.maps = {"Saturator": {"tag": "Saturator", "params": [
            ["Device On", "On"], ["Drive", "PreDrive"], ["Output", "PostDrive"],
            ["S/C Mix", "SideChain/DryWet"]]}}

    def build(self, spec):
        return rp.build(spec, core=self.core, skeletons=self.skeletons, maps=self.maps)

    def test_macro_mapping_writes_keymidi_channel_16_and_range(self):
        root = self.build({"name": "BUS", "macros": [{"name": "HITZE", "value": 40}],
                           "chains": [{"name": "A", "volume_db": -6, "devices": [
                               {"device": "Saturator", "params": {"Output": -2.0},
                                "map": {"Drive": {"macro": 0, "min": 0, "max": 12}}}]}]})
        rack = root.find("GroupDevicePreset/Device/AudioEffectGroupDevice")
        self.assertEqual(rack.find("UserName").get("Value"), "BUS")
        self.assertEqual(rack.find("MacroDisplayNames.0").get("Value"), "HITZE")
        self.assertEqual(rack.find("MacroControls.0/Manual").get("Value"), "40.0")
        self.assertEqual(rack.find("NumVisibleMacroControls").get("Value"), "1")
        self.assertEqual(len(rack.find("MacroVariations/MacroSnapshots")), 0)
        branch = root.find("GroupDevicePreset/BranchPresets/AudioEffectBranchPreset")
        self.assertEqual(branch.find("Name").get("Value"), "A")
        sat = branch.find("DevicePresets/AbletonDevicePreset/Device/Saturator")
        drive = sat.find("PreDrive")
        self.assertEqual([c.tag for c in drive][:2], ["LomId", "KeyMidi"])
        self.assertEqual(drive.find("KeyMidi/Channel").get("Value"), "16")
        self.assertEqual(drive.find("KeyMidi/NoteOrController").get("Value"), "0")
        self.assertEqual(drive.find("MidiControllerRange/Max").get("Value"), "12.0")
        self.assertEqual(sat.find("PostDrive/Manual").get("Value"), "-2.0")
        ref = branch.find("DevicePresets/AbletonDevicePreset/PresetRef/AbletonDefaultPresetRef/DeviceId")
        self.assertEqual(ref.get("Name"), "Saturator")
        vol = branch.find("MixerPreset/AbletonDevicePreset/Device/AudioBranchMixerDevice/Volume/Manual")
        self.assertAlmostEqual(float(vol.get("Value")), 10 ** (-6 / 20))
        self.assertEqual(len(root.find("GroupDevicePreset/ReturnBranchPresets")), 0)

    def test_nested_parameter_and_chain_volume_map(self):
        root = self.build({"name": "N", "chains": [{"name": "A", "volume_map": {"macro": 2, "min": -15, "max": -6},
                                                    "devices": [{"device": "Saturator", "params": {"S/C Mix": 0.5}}]}]})
        branch = root.find("GroupDevicePreset/BranchPresets/AudioEffectBranchPreset")
        self.assertEqual(branch.find(".//Saturator/SideChain/DryWet/Manual").get("Value"), "0.5")
        vol = branch.find(".//AudioBranchMixerDevice/Volume")
        self.assertEqual(vol.find("KeyMidi/NoteOrController").get("Value"), "2")
        self.assertAlmostEqual(float(vol.find("MidiControllerRange/Min").get("Value")), 10 ** (-15 / 20))

    def test_skeleton_mappings_are_dropped_and_db_ranges_become_gain(self):
        root = self.build({"name": "G", "chains": [{"name": "A", "devices": [
            {"device": "Saturator", "map": {"Drive": {"macro": 1, "min_db": 0, "max_db": 8}}}]}]})
        branch = root.find("GroupDevicePreset/BranchPresets/AudioEffectBranchPreset")
        self.assertIsNone(branch.find(".//AudioBranchMixerDevice/Volume/KeyMidi"))
        rng = branch.find(".//Saturator/PreDrive/MidiControllerRange")
        self.assertAlmostEqual(float(rng.find("Min").get("Value")), 1.0)
        self.assertAlmostEqual(float(rng.find("Max").get("Value")), 10 ** (8 / 20))

    def test_operator_names_resolve_to_the_oscillator_xml(self):
        ref = ET.fromstring("<Operator>%s</Operator>" % param("On", "true"))
        self.assertEqual(rp.resolve_key("Operator", "Ae Decay", ref, {}), "Operator.0/Envelope/DecayTime")
        self.assertEqual(rp.resolve_key("Operator", "Osc-C Level", ref, {}), "Operator.2/Volume")
        with self.assertRaises(ValueError):
            rp.resolve_key("Operator", "Volume", ref, {"Operator": {"params": [["Volume", "Wrong/Path"]]}})

    def test_unknown_parameter_is_refused_instead_of_silently_dropped(self):
        with self.assertRaises(ValueError) as e:
            self.build({"name": "X", "chains": [{"devices": [{"device": "Saturator", "params": {"Drve": 1}}]}]})
        self.assertIn("Drive", str(e.exception))

    def test_names_with_path_parts_and_non_adv_presets_are_refused(self):
        for bad in ("../x", "a/b", "..", ""):
            with self.assertRaises(ValueError):
                rp.preset_path({"name": bad}, user_library=self.root)
        with self.assertRaises(ValueError):
            self.build({"name": "P", "chains": [{"devices": [{"device": "Saturator", "preset": "/etc/hosts"}]}]})

    def test_write_produces_gzip_xml_in_the_kind_folder(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(rp.PRESET_FOLDER_ENV, None)
            path = self.write_default()
        self.assertEqual(path.parent.name, "live-cli")
        self.assertEqual(path.parent.parent.name, "Audio Effect Rack")
        with gzip.open(path) as f:
            text = f.read().decode("utf-8")
        self.assertTrue(text.startswith('<?xml version="1.0" encoding="UTF-8"?>'))
        ET.fromstring(text.split("\n", 1)[1])

    def write_default(self):
        return rp.write({"name": "W", "chains": []}, user_library=self.root / "lib",
                        core=self.core, skeletons=self.skeletons, maps=self.maps)

    def test_preset_folder_comes_from_the_environment_on_every_call(self):
        with mock.patch.dict(os.environ, {rp.PRESET_FOLDER_ENV: "mine"}):
            self.assertEqual(rp.preset_path({"name": "P"}, user_library=self.root).parent.name, "mine")
        with mock.patch.dict(os.environ, {rp.PRESET_FOLDER_ENV: "other"}):
            self.assertEqual(rp.preset_path({"name": "P", "kind": "instrument"}, user_library=self.root).parent.name, "other")
        for bad in ("../x", "a/b", ".."):
            with mock.patch.dict(os.environ, {rp.PRESET_FOLDER_ENV: bad}):
                with self.assertRaises(ValueError):
                    rp.preset_path({"name": "P"}, user_library=self.root)


class AlignTests(unittest.TestCase):
    def test_equal_counts_pair_by_order(self):
        self.assertEqual(rp.align(["Device On", "Drive"], ["On", "PreDrive"]),
                         [["Device On", "On"], ["Drive", "PreDrive"]])

    def test_hidden_xml_parameters_are_skipped(self):
        live = ["Device On", "Stereo Width", "Mono", "Balance", "Output", "Mute"]
        xml = ["On", "StereoWidth", "MidSideBalance", "Mono", "Balance", "Gain", "LegacyGain", "Mute"]
        self.assertEqual(dict(rp.align(live, xml)),
                         {"Device On": "On", "Stereo Width": "StereoWidth", "Mono": "Mono",
                          "Balance": "Balance", "Output": "Gain", "Mute": "Mute"})


class FakeParam:
    """A parameter with a log-frequency display, like Auto Filter Frequency."""

    def __init__(self, quantized=False, items=None):
        self.name = "Frequency"
        self.min, self.max = 0.0, 1.0
        self.is_quantized = quantized
        self.items = items or []
        if quantized:
            self.max = float(len(self.items) - 1)
        self.value = 0.0

    def str_for_value(self, v):
        if self.is_quantized:
            return self.items[int(round(v))]
        hz = 20 * (1000 ** v)
        return "%.2f kHz" % (hz / 1000) if hz >= 1000 else "%d Hz" % round(hz)


class DisplayTests(unittest.TestCase):
    def test_display_strings_parse_to_base_units(self):
        self.assertEqual(named_ops._display_number("4.00 kHz"), ("hz", 4000.0))
        self.assertEqual(named_ops._display_number("250 ms"), ("ms", 250.0))
        self.assertEqual(named_ops._display_number("1.20 s"), ("ms", 1200.0))
        self.assertEqual(named_ops._display_number("-inf dB")[1], float("-inf"))
        self.assertEqual(named_ops._display_number("20L"), ("pan", -20.0))
        self.assertIsNone(named_ops._display_number("Low-pass"))

    def test_semitones_degrees_ratios_fractions_and_notes_parse(self):
        self.assertEqual(named_ops._display_number("+7 st"), ("st", 7.0))
        self.assertEqual(named_ops._display_number("-48 st"), ("st", -48.0))
        self.assertEqual(named_ops._display_number("180°"), ("deg", 180.0))
        self.assertEqual(named_ops._display_number("10.0 : 1"), ("ratio", 10.0))
        self.assertEqual(named_ops._display_number("inf : 1"), ("ratio", float("inf")))
        self.assertEqual(named_ops._display_number("1/16"), ("", 0.0625))
        self.assertEqual(named_ops._display_number("1  / 16"), ("", 0.0625))
        self.assertEqual(named_ops._display_number("8"), ("", 8.0))
        self.assertEqual(named_ops._display_number("G3"), ("note", 67))
        self.assertEqual(named_ops._display_number("C-1"), ("note", 12))
        self.assertEqual(named_ops._display_number("F#0"), ("note", 30))

    def test_bisection_finds_the_value_for_a_display_text(self):
        prm = FakeParam()
        v = named_ops._value_for_display(prm, "11 kHz")
        self.assertAlmostEqual(20 * 1000 ** v, 11000, delta=60)
        with self.assertRaises(ValueError):
            named_ops._value_for_display(prm, "30 kHz")
        with self.assertRaises(ValueError):
            named_ops._value_for_display(prm, "-6 dB")

    def test_quantized_parameter_matches_an_item(self):
        prm = FakeParam(quantized=True, items=["Low-pass", "High-pass", "Band-pass"])
        self.assertEqual(named_ops._value_for_display(prm, "high-pass"), 1.0)
        with self.assertRaises(ValueError):
            named_ops._value_for_display(prm, "Notch")


class ChainPathTests(unittest.TestCase):
    def test_chain_path_reaches_a_device_inside_nested_racks(self):
        inner = types.SimpleNamespace(name="Roar", can_have_chains=False, parameters=[])
        rack2 = types.SimpleNamespace(name="Inner", can_have_chains=True,
                                      chains=[types.SimpleNamespace(devices=[inner])])
        rack1 = types.SimpleNamespace(name="Outer", can_have_chains=True,
                                      chains=[types.SimpleNamespace(devices=[]),
                                              types.SimpleNamespace(devices=[rack2])])
        song = types.SimpleNamespace(tracks=[types.SimpleNamespace(devices=[rack1])])
        self.assertIs(named_ops._device(song, {"index": 0, "device_index": 0}), rack1)
        self.assertIs(named_ops._device(song, {"index": 0, "device_index": 0,
                                               "chain_path": [1, 0, 0, 0]}), inner)
        self.assertIs(named_ops._container(song, {"index": 0, "device_index": 0,
                                                  "chain_path": [1, 0]}), rack1.chains[1])
        with self.assertRaises(ValueError):
            named_ops._device(song, {"index": 0, "device_index": 0, "chain_path": [1]})


if __name__ == "__main__":
    unittest.main()
