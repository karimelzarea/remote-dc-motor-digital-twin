"""TCP transport (owner: P3; this version written by P6 for integration).

Newline-delimited JSON. Bad or partial lines are skipped. TCP_NODELAY is on by default
so 10 ms messages are not held back by Nagle's algorithm.

Both classes share the same small interface used by the plant and the controller:
    link.send(msg_dict)      # returns False if not connected
    link.poll() -> [dict]    # all messages received since the last call (non-blocking)
    link.connected           # bool
    link.close()
"""
from __future__ import annotations

import collections
import socket
import threading
import time

from net import protocol

RECV_TIMEOUT_S = 0.2   # lets reader threads notice close() quickly (Ctrl+C fix)


class _TcpStream:
    """Shared code: one connected socket, a reader thread and a receive queue."""

    def __init__(self):
        self._sock: socket.socket | None = None
        self._rx = collections.deque()
        self._send_lock = threading.Lock()
        self._closed = threading.Event()
        self.bad_lines = 0
        self.sent = 0
        self.received = 0

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def _attach(self, sock: socket.socket, nodelay: bool) -> None:
        if nodelay:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(RECV_TIMEOUT_S)
        self._sock = sock
        threading.Thread(target=self._reader, args=(sock,), daemon=True).start()

    def _reader(self, sock: socket.socket) -> None:
        buf = b""
        while not self._closed.is_set():
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:            # peer closed
                break
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for line in lines:
                if not line.strip():
                    continue
                msg = protocol.decode(line)
                if msg is None:
                    self.bad_lines += 1
                    continue
                self.received += 1
                self._rx.append(msg)
        if self._sock is sock:
            self._sock = None
        try:
            sock.close()
        except OSError:
            pass

    def send(self, msg: dict) -> bool:
        sock = self._sock
        if sock is None:
            return False
        data = protocol.encode(msg) + b"\n"
        try:
            with self._send_lock:
                sock.sendall(data)
            self.sent += 1
            return True
        except OSError:
            self._sock = None
            return False

    def poll(self) -> list[dict]:
        out = []
        while self._rx:
            out.append(self._rx.popleft())
        return out

    def close(self) -> None:
        self._closed.set()
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()


class TcpClientLink(_TcpStream):
    """Controller side: connects to the plant, retrying until timeout_s."""

    def __init__(self, host: str, port: int, nodelay: bool = True, timeout_s: float = 10.0):
        super().__init__()
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                sock = socket.create_connection((host, port), timeout=1.0)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise ConnectionError(f"could not connect to plant at {host}:{port} (TCP)")
                time.sleep(0.1)
        self._attach(sock, nodelay)


class TcpServerLink(_TcpStream):
    """Plant side: listens; a new client replaces the old one."""

    def __init__(self, bind: str, port: int, nodelay: bool = True):
        super().__init__()
        self._nodelay = nodelay
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind((bind, port))
        self._srv.listen(1)
        self._srv.settimeout(RECV_TIMEOUT_S)
        self.clients = 0
        threading.Thread(target=self._acceptor, daemon=True).start()

    def _acceptor(self) -> None:
        while not self._closed.is_set():
            try:
                sock, _addr = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            old = self._sock
            if old is not None:
                try:
                    old.close()
                except OSError:
                    pass
            self._rx.clear()
            self.clients += 1
            self._attach(sock, self._nodelay)

    def close(self) -> None:
        super().close()
        try:
            self._srv.close()
        except OSError:
            pass
