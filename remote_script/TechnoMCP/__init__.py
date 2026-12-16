# TechnoMCP — Ableton Live Remote Script
# Runs inside Ableton Live 12's embedded Python (~3.11, stdlib only).
# Opens a TCP server that the `live` CLI and the MCP server connect to.
from _Framework.ControlSurface import ControlSurface

from .server import TCPServer


def create_instance(c_instance):
    """Entry point Ableton calls to load this Remote Script."""
    return TechnoMCP(c_instance)


class TechnoMCP(ControlSurface):
    """Thin ControlSurface that owns the TCP bridge server."""

    def __init__(self, c_instance):
        ControlSurface.__init__(self, c_instance)
        self._server = None
        self.log_message("TechnoMCP: initializing")
        try:
            self._server = TCPServer(self)
            self._server.start()
            self.show_message("TechnoMCP: listening on port 19845")
            self.log_message("TechnoMCP: ready")
        except Exception as e:
            self.log_message("TechnoMCP: start failed: " + str(e))
            self.show_message("TechnoMCP: start FAILED - " + str(e))

    def disconnect(self):
        self.log_message("TechnoMCP: disconnecting")
        if self._server is not None:
            try:
                self._server.stop()
            except Exception as e:
                self.log_message("TechnoMCP: server stop error: " + str(e))
        ControlSurface.disconnect(self)
