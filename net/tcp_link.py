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
