# ableton-live-cli

Control **Ableton Live** from the shell with `live`, or from an MCP client
(Claude Code, Codex, ...) through the same bridge.

```sh
live ping
live get song.tempo
live set song.tempo 138
live call song.create_midi_track -1
live info song.tracks.0
live op list_tracks
live op set_volume index=3 volume=0.7
live rack 2 racks/kick.json          # rack with mapped macros
```

Values are read as JSON where they parse (`138` -> 138, `true` -> true,
`'{"$ref": "song.tracks.3"}'` -> a Live object), otherwise kept as text.
`op` runs a named operation of the Remote Script (the same names as the MCP
tools). Output is JSON; the exit code is 1 when Live answers with an error.

Two parts talk over a plain **TCP** socket:

- a **Remote Script** (`TechnoMCP`) that runs inside Live's embedded Python and
  exposes the **Live Object Model** (LOM);
- the **`live` CLI** and an **MCP server**, both small Python clients of that
  Remote Script.

## Install

Requires [uv](https://docs.astral.sh/uv/) and Python 3.11+.

```sh
git clone <this repo> ableton-live-cli && cd ableton-live-cli
uv sync
uv run live --help
```

**1. Install the Remote Script** into Ableton's User Library:

```sh
scripts/install-remote-script.sh        # symlink (default)
scripts/install-remote-script.sh --copy # fallback if Live ignores the symlink
```

**2. Enable it in Live:** Settings -> Link/Tempo/MIDI -> set a free Control
Surface slot to `TechnoMCP` (Input/Output = None). Restart Live. The Remote
Script then listens on TCP port **19845**. (The script keeps the name
`TechnoMCP` so that existing Live setups keep their control surface slot.)

**3. Optional, rack presets:** `live rack` and the MCP tool `build_rack` write
rack presets into `User Library/Presets/.../<folder>/`. The folder defaults to
`live-cli`; set `ABLETON_LIVE_CLI_PRESET_FOLDER` to use another one (letters,
digits, space, `.`, `(`, `)`, `-`).

## Why a TCP bridge and a generic resolver

Most Ableton MCPs build on `ableton-js`, which talks to Live over **UDP**.
UDP is connectionless: packets drop, the handshake silently dies, and the
only recovery is killing and respawning the whole MCP process ("Ableton is
not connected"). This project uses **TCP** with a per-request stateless
client: if Live briefly goes away, exactly one request fails and the next one
reconnects. No respawn, no manual cleanup.

The second idea is a **generic LOM resolver**. Instead of hand-mapping a
fixed set of commands, the Remote Script exposes `get` / `set` / `call` /
`info` over *any* dotted LOM path:

```
song.tempo
song.tracks.3.mixer_device.sends.0.value
song.tracks.3.devices.0.parameters.5.value
```

So even where no named convenience tool exists, the client can still reach
the property; `info` (CLI) / `live_info` (MCP) lists an object's members at
runtime for discovery. Named operations (tracks, clips, mixer, devices, ...)
sit on top for ergonomics.

## Measured reach in Live 12.4.16 (2026-12-07)

Read with `live_info` against a running Live, not from docs:

- **Generic, no named tool needed:** `Track.create_audio_clip(path, time)`
  places an audio file in the arrangement, `ClipSlot.create_audio_clip(path)`
  in a Session slot; `Track.insert_device(name, index)` inserts a Live device
  by name; `Song.move_device`, `Song.begin_undo_step`/`end_undo_step`,
  `Application.press_current_dialog_button(i)` (German save dialog: 0 = no,
  1 = cancel, 2 = yes).
- **Live objects as arguments:** `live_set` and `live_call` take
  `{"$ref": "<lom path>"}` and pass that Live object, e.g. a RoutingType or
  a DeviceParameter.
- **Automation, Session:** envelopes can be created only in Session clips
  (`set_clip_automation` with `scene`). Arrangement clips refuse
  (`Not a session clip`), and `duplicate_clip_to_arrangement` does not carry a
  Session clip's envelope along.
- **Automation, Arrangement:** not drawable through the API, but recordable
  like a hand on a knob: `record_automation(param, points)` plays the section
  (audibly, in real time) with arrangement recording on and sets the value on
  every Live tick from the song position. Read back on playback: the curve
  follows the points. Armed tracks are disarmed for the run (Live arms a track
  when a device is inserted, and an armed track would record over its clips).
- **Racks with mapped macros (2026-12-15):** the API builds racks
  (`insert_device`, `RackDevice.insert_chain`, `Chain.insert_device`) but has
  no call that maps a macro (`macros_mapped` is read-only). `build_rack` /
  `live rack <track> <spec.json>` therefore writes a rack preset
  (`server/rack_preset.py`) into `User Library/Presets/.../live-cli/` (folder name from
  `ABLETON_LIVE_CLI_PRESET_FOLDER`) and loads
  it. In the preset a mapped parameter carries `<KeyMidi>` Channel 16,
  NoteOrController = macro index, and `MidiControllerRange` is the sweep.
  Measured: Auto Filter Frequency on macro 1 with 200 Hz..4 kHz reads 200 Hz,
  905 Hz, 4.00 kHz at macro 0, 64, 127; Live reports the target as
  `is_enabled: false`. Devices are written with only the named parameters,
  Live fills the rest with defaults. Parameter names as Live shows them are
  translated to the preset's XML paths through `server/device_params.json`,
  learned per device type from Live (same order as the XML, hidden XML-only
  parameters skipped). Chain faders can sit on a macro (`volume_map`).
- **Nested devices:** `get_device_params`, `set_device_param(s)`,
  `delete_device`, `replace_simpler_sample` take `chain_path`
  `[chain, device, ...]`; `list_devices` shows chains and mapped macros.
- **Display values:** `set_device_param(display=...)` and
  `set_device_params({name: text})` set a parameter by the text Live shows
  (`11 kHz`, `-6 dB`, `250 ms`, `20L`, `+7 st`, `180°`, `10 : 1`, `1/16`,
  `G3`, `Low-pass`): item match for quantized parameters, bisection over
  `str_for_value` otherwise. Needed because Live reports many values
  normalized (Auto Filter Frequency 0.33 = 200 Hz). `set_display(path, text)`
  does the same for any parameter at an LOM path (mixer volume, sends,
  return-track devices); with `control` it moves a rack macro until the
  mapped parameter shows the text. `set_device_params(path=...)` reaches
  devices on return tracks.
- **Notes:** `add_notes`, `get_notes`, `remove_notes` work on Session clips
  (`scene`) as well and carry `probability` and `velocity_deviation`.
- **Not in the API:** reversing an audio clip, grouping tracks, saving the
  set, exposing plugin parameters (Configure), export/bounce. Saving works
  through Live's menu in the background (computer use `app_menu`
  Datei > Live-Set sichern); grouping needs a multi-track selection by
  keyboard and mouse (Cmd+G). A first save of a set outside a Live project
  folder opens the macOS save panel: create `Ableton Project Info/` next to
  the .als first.
- **Listening from a script:** an audio track with input `Resampling`,
  armed, monitor Off, records the master into a Session slot; the file lands
  in the project's `Samples/Recorded/`.

## Shell notes

`live` is the console entry point of this package (`uv run live ...` inside a
clone, or `uv tool install .` to put it on your PATH).

## MCP server

The same operations are available to MCP clients as tools (`live_get`,
`live_set`, `live_call`, `live_info` and named tools). Register the server
with your client; for Claude Code merge `manifest/mcp.json.fragment` into the
project `.mcp.json`, with the path of your clone:

```json
{
  "mcpServers": {
    "ableton-live-cli": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/ableton-live-cli", "python", "-m", "server"],
      "env": { "ABLETON_LIVE_CLI_PRESET_FOLDER": "live-cli" }
    }
  }
}
```

## Layout

```
server/                 Python package (CLI and MCP server)
  cli.py                 the `live` command
  __main__.py            MCP server (FastMCP over stdio): python -m server
  bridge.py              TCP client + transparent reconnect
  tools_generic.py       live_get / live_set / live_call / live_info
  tools_named.py         named convenience tools
  rack_preset.py         rack presets (.adg) with chains and macro mappings
  rack_live.py           learn parameter names, load presets, check mappings
  device_params.json     Live parameter name -> preset XML path, per device
remote_script/TechnoMCP/ Ableton Remote Script (Live's Python, stdlib only)
  server.py              TCP server + length-prefix framing
  dispatch.py            main-thread hop (Live's API is not thread-safe)
  resolver.py            generic LOM resolver
  named_ops.py           named operations
scripts/install-remote-script.sh
scripts/smoke.py         end-to-end check against a running Live (see below)
manifest/mcp.json.fragment
tests/                  unittest suite (no Live, no network)
```

## Tests

The suite needs neither a running Ableton Live nor a network connection nor an
extra dependency (only `unittest` from the standard library):

```sh
uv run python -m unittest discover -s tests -v
```

It runs in about two seconds. `Live` and `_Framework` exist only inside
Ableton; `tests/_support.py` puts stubs into `sys.modules` and provides a fake
object model made of plain Python objects. The tests never open the production
port 19845: the bridge tests use fake sockets, a socket pair and loopback on
127.0.0.1 with an OS-assigned port.

| File | Covers |
|---|---|
| `tests/test_framing.py` | length-prefix framing on both sides (big-endian, UTF-8, 8 MB cap, partial packets, break in the middle of a frame) and the response format `{id, ok, result}` / `{id, ok:false, error, trace}` |
| `tests/test_resolver.py` | dotted LOM paths for `get` / `set` / `call` / `info` against a fake object model: indexes, roots, depth, float fallback, error cases, refusal of `_` segments and of attributes on plain Python values |
| `tests/test_dispatch.py` | main-thread hop, timeout when Live hangs, error propagation with trace |
| `tests/test_bridge.py` | delivery rules (no double send of writing requests, replacement of dead idle connections), reconnect (exactly one request fails, the next reconnects), request IDs, backoff, broken responses, parallel callers, end to end against the real `TCPServer` |
| `tests/test_registration.py` | importing `server.__main__` registers all tools (at least 79) without connecting; every tool points to an existing remote operation; tool arguments arrive as parameters of the operations |
| `tests/test_rack.py`, `tests/test_automation.py`, `tests/test_cli.py` | rack preset generation (including the preset folder setting), automation recording, CLI parsing |

`scripts/smoke.py` is not part of the suite: it creates temporary objects in
Live and needs a running Live with a saved test set.

## Delivery rules of the bridge

- A request that never left the bridge (connect or send failed) is retried up
  to twice, with a growing pause.
- Reading requests (`get`, `info`, `ping`) are also retried when only the
  response was lost.
- Writing requests (`set`, `call`, `named`) are never sent twice. If the
  connection breaks after sending, the bridge reports an error: Live may or
  may not have applied the change. Read the state back, then decide.
- An idle connection that Live has already closed (restart) is replaced before
  sending, so a Live restart does not cost a writing request.
- A result that cannot be written as JSON comes back as an error envelope
  instead of a dropped connection. This fix lives in the Remote Script and
  takes effect after the next start of Live.

## Security

The Remote Script listens on `127.0.0.1:19845` only and has no login: every
process of your user on this machine can control Live (and read and change
its set). The port is local only, and browsers cannot reach raw TCP, so web
pages cannot talk to it. Do not forward the port. The generic resolver refuses
path segments that start with `_` (`__class__`, `__globals__`, ...) and reads
attributes only from Live's own objects (Boost.Python instances); an index is
allowed on those and on lists and tuples, and the walk never continues
through a plain value (`song.name.format`, `song.tempo.real` are refused). A
path or `{"$ref": ...}` can therefore only reach Live Object Model
attributes, never Python internals of Live's process.

## Protocol

Length-prefix framing: `[4-byte big-endian uint32 body length][UTF-8 JSON]`,
8 MB cap. Request `{id, op, path?, value?, args?, name?, params?}` ->
response `{id, ok, result}` or `{id, ok:false, error, trace}`.

## Credits

Architecture informed by [ahujasid/ableton-mcp](https://github.com/ahujasid/ableton-mcp)
(the TCP Remote Script approach) and [ideoforms/AbletonOSC](https://github.com/ideoforms/AbletonOSC)
(the LOM address-space reference). No code is copied from either; both are MIT.

## License

MIT, see [LICENSE](LICENSE).
