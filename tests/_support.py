"""Gemeinsame Test-Hilfen: Importpfade, Live-Stubs und Fakes.

Das Remote Script importiert auf Modulebene `Live` und
`_Framework.ControlSurface`, die es nur in Ableton Live gibt. Dieses Modul
legt minimale Ersatzmodule in `sys.modules`, bevor ein Test `TechnoMCP`
importiert. Die Stubs bilden nur ab, was die getesteten Module wirklich
anfassen; Produktivcode wird nicht veraendert.
"""
import json
import queue
import struct
import sys
import threading
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REMOTE_SCRIPT_DIR = ROOT / "remote_script"

for _p in (str(REMOTE_SCRIPT_DIR), str(ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


# --- Live / _Framework stubs ------------------------------------------------

class _Application:
    """Stub for Live.Application; tests set `instance` to a fake app."""

    instance = None

    @staticmethod
    def get_application():
        return _Application.instance


def install_live_stubs():
    if "Live" not in sys.modules:
        live = types.ModuleType("Live")
        live.Application = _Application
        live.Clip = types.SimpleNamespace(
            MidiNoteSpecification=lambda **kw: types.SimpleNamespace(**kw)
        )
        sys.modules["Live"] = live
    if "_Framework" not in sys.modules:
        framework = types.ModuleType("_Framework")
        framework.__path__ = []
        cs_module = types.ModuleType("_Framework.ControlSurface")

        class ControlSurface:
            def __init__(self, c_instance):
                self._c_instance = c_instance

            def log_message(self, *args):
                pass

            def show_message(self, *args):
                pass

            def disconnect(self):
                pass

        cs_module.ControlSurface = ControlSurface
        framework.ControlSurface = cs_module
        sys.modules["_Framework"] = framework
        sys.modules["_Framework.ControlSurface"] = cs_module


install_live_stubs()


# --- fake Live Object Model -------------------------------------------------

class instance:
    """Stand-in for Boost.Python.instance, the base of every real Live object;
    the resolver reads attributes only from objects that have it in their MRO."""


instance.__module__ = "Boost.Python"


class LiveObject(instance):
    """Base of the fake Live objects below (real ones derive from LomObject)."""


class Param(LiveObject):
    def __init__(self, name, value, min=0.0, max=1.0):
        self.name = name
        self.value = value
        self.min = min
        self.max = max


class MixerDevice(LiveObject):
    def __init__(self, volume=0.85, sends=(0.0, 0.0)):
        self.volume = Param("Track Volume", volume)
        self.panning = Param("Track Panning", 0.0, -1.0, 1.0)
        self.sends = [Param("Send %s" % chr(65 + i), v) for i, v in enumerate(sends)]


class Device(LiveObject):
    def __init__(self, name, params):
        self.name = name
        self.class_name = name.replace(" ", "")
        self.parameters = [Param(n, v) for n, v in params]


class Track(LiveObject):
    def __init__(self, name, sends=(0.0, 0.0), devices=()):
        self.name = name
        self.mixer_device = MixerDevice(sends=sends)
        self.devices = list(devices)


class SongView(LiveObject):
    def __init__(self, selected_track):
        self.selected_track = selected_track


class Song(LiveObject):
    def __init__(self):
        self.tempo = 128.0
        self.tracks = [
            Track("KICK", sends=(0.1, 0.2), devices=[Device("Drum Buss", [("Drive", 0.3)])]),
            Track("BASS", sends=(0.3, 0.4)),
            Track("HATS", devices=[Device("EQ Eight", [("Device On", 1.0), ("1 Gain A", 0.5)])]),
        ]
        self.view = SongView(self.tracks[1])
        self.grid = [[1, 2], [3]]
        self.created = []

    def create_midi_track(self, index=-1):
        track = Track("MIDI %d" % (len(self.tracks) + 1))
        if index == -1:
            self.tracks.append(track)
        else:
            self.tracks.insert(index, track)
        self.created.append(index)
        return track


class Application(LiveObject):
    def get_major_version(self):
        return 12


# --- fake control surfaces --------------------------------------------------

class InlineCS:
    """Control surface whose schedule_message runs the task immediately."""

    def __init__(self, song=None):
        self._song = song if song is not None else Song()
        self.logs = []

    def song(self):
        return self._song

    def log_message(self, msg):
        self.logs.append(msg)

    def schedule_message(self, delay, fn):
        fn()


class MainThreadCS(InlineCS):
    """Simulates Live's main thread: scheduled tasks run on a worker thread,
    and schedule_message asserts when called from that thread (like Live)."""

    def __init__(self, song=None):
        super().__init__(song)
        self.song_threads = []
        self._tasks = queue.Queue()
        self.thread = threading.Thread(target=self._run, name="live-main", daemon=True)
        self.thread.start()

    def _run(self):
        while True:
            task = self._tasks.get()
            if task is None:
                return
            task()

    def schedule_message(self, delay, fn):
        if threading.current_thread() is self.thread:
            raise AssertionError("already on main thread")
        self._tasks.put(fn)

    def song(self):
        self.song_threads.append(threading.current_thread())
        return self._song

    def close(self):
        self._tasks.put(None)
        self.thread.join(1.0)


# --- fake sockets -----------------------------------------------------------

def frame(body):
    """Encode one wire frame the way the protocol specifies it."""
    if isinstance(body, str):
        body = body.encode("utf-8")
    return struct.pack(">I", len(body)) + body


class ChunkedSocket:
    """recv() hands out at most `max_chunk` bytes per call; b'' means EOF."""

    def __init__(self, data=b"", max_chunk=1 << 30):
        self._buf = bytearray(data)
        self.max_chunk = max_chunk
        self.recv_sizes = []
        self.sent = bytearray()

    def recv(self, n):
        self.recv_sizes.append(n)
        take = min(n, self.max_chunk, len(self._buf))
        out = bytes(self._buf[:take])
        del self._buf[:take]
        return out

    def sendall(self, data):
        self.sent += data

    @property
    def remaining(self):
        return bytes(self._buf)


class FakeConn:
    """Stands in for one TCP connection to the Remote Script.

    Each framed request sent via sendall is decoded and answered by
    `handler(request) -> dict | bytes`; a dict is framed as JSON, bytes are
    queued raw. recv() returns small chunks to exercise reassembly."""

    def __init__(self, handler=None, fail_send=None, fail_recv=None, chunk=3, yield_gil=False):
        self.handler = handler or echo_handler
        self.fail_send = fail_send
        self.fail_recv = fail_recv
        self.chunk = chunk
        self.yield_gil = yield_gil
        self.inbox = bytearray()
        self.requests = []
        self.bytes_read = 0
        self.closed = False
        self.timeout = None

    def settimeout(self, t):
        self.timeout = t

    def sendall(self, data):
        if self.closed:
            raise OSError("send on closed fake socket")
        if self.fail_send is not None:
            raise self.fail_send
        (length,) = struct.unpack(">I", bytes(data[:4]))
        body = bytes(data[4:])
        assert len(body) == length, "frame header does not match body length"
        request = json.loads(body.decode("utf-8"))
        self.requests.append(request)
        if self.yield_gil:
            threading.Event().wait(0.0005)
        response = self.handler(request)
        if isinstance(response, (bytes, bytearray)):
            self.inbox += response
        else:
            self.inbox += frame(json.dumps(response))

    def recv(self, n):
        if self.closed:
            raise OSError("recv on closed fake socket")
        if self.fail_recv is not None:
            raise self.fail_recv
        if self.yield_gil:
            threading.Event().wait(0.0001)
        take = min(n, self.chunk, len(self.inbox))
        out = bytes(self.inbox[:take])
        del self.inbox[:take]
        self.bytes_read += take
        return out

    def close(self):
        self.closed = True


def echo_handler(request):
    return {"id": request["id"], "ok": True, "result": {"echo": request}}


class Connector:
    """Replacement for socket.create_connection with a script of outcomes:
    each entry is a FakeConn (returned) or an exception (raised)."""

    def __init__(self, *script):
        self.script = list(script)
        self.addresses = []
        self.timeouts = []

    def __call__(self, address, timeout=None):
        self.addresses.append(address)
        self.timeouts.append(timeout)
        if not self.script:
            raise AssertionError("unexpected extra connection attempt")
        outcome = self.script.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def remote_handler(control_surface):
    """FakeConn handler that runs each request through the real Remote Script
    pipeline (TCPServer._process -> dispatch -> resolver/named_ops) against
    the fake Live in `control_surface`. Returns the framed response bytes."""
    from TechnoMCP import server as remote

    srv = remote.TCPServer(control_surface)

    def handler(request):
        return frame(srv._process(json.dumps(request).encode("utf-8")))

    return handler
