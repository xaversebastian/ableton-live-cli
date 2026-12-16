"""Generic Live Object Model bridge tools — reach any LOM property."""


def register(mcp, bridge):
    @mcp.tool()
    def ping() -> dict:
        """Check the bridge to Ableton is alive (no LOM access — answers even
        if Live's main thread is busy)."""
        return bridge.call("ping")

    @mcp.tool()
    def live_get(path: str, depth: int = 1) -> object:
        """Read any Live Object Model property.

        Path is dot-separated; numeric segments are list indices. Roots:
        song, app, view. Example: 'song.tracks.3.mixer_device.sends.0.value'.
        depth controls how deep nested LOM objects expand (default 1)."""
        return bridge.call("get", path=path, depth=depth)

    @mcp.tool()
    def live_set(path: str, value: int | float | str | bool | dict) -> object:
        """Set any writable LOM property. Example: live_set('song.tempo', 138).
        For a property that wants a Live object, pass {"$ref": "<lom path>"},
        e.g. live_set('song.tracks.3.input_routing_type',
        {"$ref": "song.tracks.3.available_input_routing_types.1"})."""
        return bridge.call("set", path=path, value=value)

    @mcp.tool()
    def live_call(path: str, args: list | None = None) -> object:
        """Call any LOM method. Example: live_call('song.create_midi_track', [-1]).
        An argument {"$ref": "<lom path>"} is passed as that Live object, e.g.
        live_call('song.tracks.5.arrangement_clips.0.automation_envelope',
        [{"$ref": "song.tracks.5.devices.2.parameters.4"}])."""
        return bridge.call("call", path=path, args=args or [])

    @mcp.tool()
    def live_info(path: str) -> object:
        """Discover an LOM object at runtime: its type and available members
        (dir()). Use this to navigate the LOM without external docs."""
        return bridge.call("info", path=path)
