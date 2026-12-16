"""TCP client to the TechnoMCP Remote Script, with transparent reconnect.

The socket is treated as stateless per request: if Live briefly goes away,
exactly one request fails and the next reconnects. No process respawn, no
manual cleanup — this is the fix for the ableton-js "not connected" problem.

Delivery rules:
- A request that never left the bridge (connect or send failed) is retried.
- A read-only request (`get`, `info`, `ping`) is also retried when the answer
  is lost; repeating it is harmless.
- A mutating request (`set`, `call`, `named`) is never sent twice. If the
  connection breaks after it was sent, the caller gets an error saying that
  Live may or may not have applied it.
- An idle connection that Live already closed is replaced before sending, so
  a restart of Live does not cost a mutating request.
"""
import json
import socket
import struct
import threading
import time

HOST = "127.0.0.1"
PORT = 19845
MAX_FRAME = 8 * 1024 * 1024
CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 30.0
READ_ONLY_OPS = frozenset({"get", "info", "ping"})


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("socket closed by peer")
        buf += chunk
    return buf


def _recv_frame(sock):
    (length,) = struct.unpack(">I", _recv_exact(sock, 4))
    if length > MAX_FRAME:
        raise ValueError("frame too large: %d bytes" % length)
    return _recv_exact(sock, length)


def _send_frame(sock, body):
    sock.sendall(struct.pack(">I", len(body)) + body)


def _peer_closed(sock):
    """True when the peer already closed this idle connection (Live restarted)."""
    try:
        sock.settimeout(0.0)
        try:
            return sock.recv(1, socket.MSG_PEEK) == b""
        finally:
            sock.settimeout(READ_TIMEOUT)
    except (BlockingIOError, InterruptedError):
        return False  # nothing to read: the connection is alive and idle
    except (AttributeError, TypeError):
        return False  # socket double without MSG_PEEK support
    except OSError:
        return True


class AbletonBridge:
    def __init__(self, host=HOST, port=PORT):
        self.host = host
        self.port = port
        self._sock = None
        self._lock = threading.Lock()
        self._counter = 0

    def _connect(self):
        s = socket.create_connection((self.host, self.port), timeout=CONNECT_TIMEOUT)
        s.settimeout(READ_TIMEOUT)
        self._sock = s

    def _close(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None

    def request(self, payload, retries=2):
        last_err = None
        attempts = retries + 1
        for attempt in range(attempts):
            sent = False
            try:
                with self._lock:
                    if self._sock is not None and _peer_closed(self._sock):
                        self._close()
                    if self._sock is None:
                        self._connect()
                    self._counter += 1
                    framed = dict(payload, id=self._counter)
                    _send_frame(self._sock, json.dumps(framed).encode("utf-8"))
                    sent = True
                    raw = _recv_frame(self._sock)
                return json.loads(raw.decode("utf-8"))
            except (OSError, ConnectionError, EOFError, ValueError) as e:
                last_err = e
                with self._lock:
                    self._close()
                if sent and payload.get("op") not in READ_ONLY_OPS:
                    return {
                        "ok": False,
                        "error": (
                            "Connection to Ableton was lost after the request was sent (%s). "
                            "Live may or may not have applied it; it was not sent again. "
                            "Read the state back before repeating the call." % e
                        ),
                    }
                if attempt < attempts - 1:
                    time.sleep(0.3 * (attempt + 1))
        return {
            "ok": False,
            "error": (
                "Ableton unreachable after %d attempts: %s. "
                "Is Live running with the TechnoMCP control surface enabled "
                "(Preferences -> Link/Tempo/MIDI, port %d)?"
                % (retries + 1, last_err, self.port)
            ),
        }

    def call(self, op, **kw):
        """Send an op, return the result payload (or a {'error': ...} dict)."""
        resp = self.request(dict(op=op, **kw))
        if not resp.get("ok"):
            out = {"error": resp.get("error", "unknown error")}
            if resp.get("trace"):
                out["trace"] = resp["trace"]
            return out
        return resp.get("result")
