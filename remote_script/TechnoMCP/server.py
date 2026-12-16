# TCP server for the TechnoMCP Remote Script.
# Length-prefix framing: [4-byte big-endian uint32 body length][UTF-8 JSON body].
import json
import socket
import struct
import threading
import time
import traceback

from .dispatch import handle_request

HOST = "127.0.0.1"
PORT = 19845
MAX_FRAME = 8 * 1024 * 1024  # 8 MB cap


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def recv_frame(sock):
    header = _recv_exact(sock, 4)
    if header is None:
        return None
    (length,) = struct.unpack(">I", header)
    if length > MAX_FRAME:
        raise ValueError("frame too large: %d bytes" % length)
    return _recv_exact(sock, length)


def send_frame(sock, body):
    sock.sendall(struct.pack(">I", len(body)) + body)


class TCPServer:
    """Accept loop + per-client handler threads. LOM access is hopped onto
    Live's main thread inside dispatch.handle_request."""

    def __init__(self, control_surface):
        self.cs = control_surface
        self._sock = None
        self._thread = None
        self._running = False
        self._clients = []

    def start(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((HOST, PORT))
        self._sock.listen(5)
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop)
        self._thread.daemon = True
        self._thread.start()
        self.cs.log_message("TechnoMCP TCPServer on %s:%d" % (HOST, PORT))

    def stop(self):
        self._running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(1.0)

    def _accept_loop(self):
        self._sock.settimeout(1.0)
        while self._running:
            try:
                client, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except Exception as e:
                if self._running:
                    self.cs.log_message("TechnoMCP accept error: " + str(e))
                time.sleep(0.5)
                continue
            t = threading.Thread(target=self._handle_client, args=(client,))
            t.daemon = True
            t.start()
            self._clients = [c for c in self._clients if c.is_alive()]
            self._clients.append(t)

    def _handle_client(self, client):
        client.settimeout(None)
        try:
            while self._running:
                try:
                    body = recv_frame(client)
                except Exception as e:
                    self.cs.log_message("TechnoMCP recv error: " + str(e))
                    break
                if body is None:
                    break
                send_frame(client, self._process(body))
        except Exception as e:
            self.cs.log_message("TechnoMCP client error: " + str(e))
        finally:
            try:
                client.close()
            except Exception:
                pass

    def _process(self, body):
        req_id = None
        try:
            request = json.loads(body.decode("utf-8"))
            req_id = request.get("id")
            result = handle_request(self.cs, request)
            # Serialize inside the try: a result that is not JSON-serializable
            # must come back as an error envelope, not as a dropped connection.
            return json.dumps({"id": req_id, "ok": True, "result": result}).encode("utf-8")
        except Exception as e:
            payload = {
                "id": req_id,
                "ok": False,
                "error": str(e),
                "trace": traceback.format_exc(),
            }
        return json.dumps(payload).encode("utf-8")
