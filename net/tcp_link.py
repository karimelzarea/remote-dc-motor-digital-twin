"""Reusable TCP transport for P3 (newline-delimited JSON frames)."""
from __future__ import annotations
import socket
import time
from typing import Any
from .protocol import TCPFrameDecoder, encode_message, ProtocolError

class TCPLinkError(ConnectionError):
    """Raised for TCP transport failures."""

class TCPTimeout(TCPLinkError):
    """Raised when no complete TCP message arrives before the socket timeout."""

class TCPLink:
    """TCP client link with framing, TCP_NODELAY, timeouts and reconnect support."""
    def __init__(self, host: str, port: int, *, timeout: float = 2.0,
                 tcp_nodelay: bool = True, reconnect_attempts: int = 3,
                 reconnect_delay: float = 0.25) -> None:
        self.host, self.port = host, int(port)
        self.timeout = timeout
        self.tcp_nodelay = tcp_nodelay
        self.reconnect_attempts = max(0, reconnect_attempts)
        self.reconnect_delay = max(0.0, reconnect_delay)
        self._socket: socket.socket | None = None
        self._decoder = TCPFrameDecoder()
        self._pending: list[dict[str, Any]] = []

    @property
    def connected(self) -> bool:
        return self._socket is not None

    def connect(self) -> None:
        self.close()
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            sock.settimeout(self.timeout)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, int(self.tcp_nodelay))
            self._socket = sock
            self._decoder = TCPFrameDecoder()
            self._pending.clear()
        except OSError as exc:
            self._socket = None
            raise TCPLinkError(f"Could not connect to {self.host}:{self.port}: {exc}") from exc

    def send(self, message: dict[str, Any]) -> None:
        if self._socket is None:
            raise TCPLinkError("Not connected; call connect() first")
        try:
            self._socket.sendall(encode_message(message))
        except (OSError, ProtocolError) as exc:
            self.close()
            raise TCPLinkError(f"TCP send failed: {exc}") from exc

    def receive(self) -> dict[str, Any]:
        if self._socket is None:
            raise TCPLinkError("Not connected; call connect() first")
        while not self._pending:
            try:
                chunk = self._socket.recv(4096)
                if not chunk:
                    self.close()
                    raise TCPLinkError("Peer closed the connection")
                self._pending.extend(self._decoder.feed(chunk))
            except socket.timeout as exc:
                raise TCPTimeout("TCP receive timed out") from exc
            except (OSError, ProtocolError) as exc:
                self.close()
                if isinstance(exc, TCPLinkError):
                    raise
                raise TCPLinkError(f"TCP receive failed: {exc}") from exc
        return self._pending.pop(0)

    def reconnect(self) -> None:
        last_error: Exception | None = None
        for attempt in range(self.reconnect_attempts + 1):
            try:
                self.connect()
                return
            except TCPLinkError as exc:
                last_error = exc
                if attempt < self.reconnect_attempts:
                    time.sleep(self.reconnect_delay)
        raise TCPLinkError(f"Reconnect failed after {self.reconnect_attempts + 1} attempts: {last_error}")

    def close(self) -> None:
        sock, self._socket = self._socket, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def __enter__(self) -> "TCPLink":
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

class TCPServerLink:
    """Small reusable TCP listener; accepts one client at a time."""
    def __init__(self, host: str = "0.0.0.0", port: int = 5000, *, timeout: float = 1.0,
                 tcp_nodelay: bool = True) -> None:
        self.host, self.port, self.timeout = host, int(port), timeout
        self.tcp_nodelay = tcp_nodelay
        self._listener: socket.socket | None = None
        self._client: socket.socket | None = None
        self._decoder = TCPFrameDecoder()
        self._pending: list[dict[str, Any]] = []

    def start(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((self.host, self.port))
        listener.listen(1)
        listener.settimeout(self.timeout)
        self._listener = listener

    def accept(self) -> tuple[str, int]:
        if self._listener is None:
            raise TCPLinkError("Call start() before accept()")
        try:
            self._client, address = self._listener.accept()
            self._client.settimeout(self.timeout)
            self._client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, int(self.tcp_nodelay))
            self._decoder, self._pending = TCPFrameDecoder(), []
            return address
        except OSError as exc:
            raise TCPLinkError(f"Accept failed: {exc}") from exc

    def receive(self) -> dict[str, Any]:
        if self._client is None:
            raise TCPLinkError("No connected client")
        while not self._pending:
            try:
                chunk = self._client.recv(4096)
                if not chunk:
                    self.close_client()
                    raise TCPLinkError("Client disconnected")
                self._pending.extend(self._decoder.feed(chunk))
            except socket.timeout as exc:
                raise TCPTimeout("TCP receive timed out") from exc
            except (OSError, ProtocolError) as exc:
                self.close_client()
                if isinstance(exc, TCPLinkError): raise
                raise TCPLinkError(f"TCP receive failed: {exc}") from exc
        return self._pending.pop(0)

    def send(self, message: dict[str, Any]) -> None:
        if self._client is None:
            raise TCPLinkError("No connected client")
        try:
            self._client.sendall(encode_message(message))
        except (OSError, ProtocolError) as exc:
            self.close_client()
            raise TCPLinkError(f"TCP send failed: {exc}") from exc

    def close_client(self) -> None:
        client, self._client = self._client, None
        if client:
            try: client.close()
            except OSError: pass

    def close(self) -> None:
        self.close_client()
        if self._listener:
            try: self._listener.close()
            except OSError: pass
            self._listener = None

    def __enter__(self) -> "TCPServerLink":
        self.start(); return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


# =====================================================================================
# Non-blocking interface used by controller/controller_client.py and plant/plant_server.py
# (send(), poll(), connected, close()). Kept next to P3's blocking TCPLink/TCPServerLink
# so both work; same newline-delimited JSON framing.
# =====================================================================================
import collections
import threading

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
    """Controller side: connects to the plant and reconnects if the connection drops.

    wait=True blocks until connected (ConnectionError after timeout_s). wait=False returns
    at once and connects in the background; send() returns False until then.
    """
    RETRY_S = 0.1

    def __init__(self, host: str, port: int, nodelay: bool = True, timeout_s: float = 10.0,
                 wait: bool = True):
        super().__init__()
        self._addr, self._nodelay = (host, port), nodelay
        if wait:
            self._connect_blocking(timeout_s)
        threading.Thread(target=self._keep_connected, daemon=True).start()

    def _connect_blocking(self, timeout_s: float) -> None:
        host, port = self._addr
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                sock = socket.create_connection((host, port), timeout=1.0)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise ConnectionError(f"could not connect to plant at {host}:{port} (TCP)")
                time.sleep(0.1)
        self._attach(sock, self._nodelay)

    def _keep_connected(self) -> None:
        while not self._closed.is_set():
            if self._sock is None:
                try:
                    sock = socket.create_connection(self._addr, timeout=1.0)
                except OSError:
                    pass
                else:
                    if self._closed.is_set():      # close() was called while connecting
                        sock.close()
                        return
                    self._attach(sock, self._nodelay)
            self._closed.wait(self.RETRY_S)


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
