"""UDP transport (owner: P4; this version written by P6 for integration).

One JSON message per datagram. SeqTracker counts lost and out-of-order messages from the
seq field; out-of-order messages are reported so the receiver can discard them.

Same interface as tcp_link: send(), poll(), connected, close().
"""
from __future__ import annotations

import collections
import socket
import threading

from net import protocol

RECV_TIMEOUT_S = 0.2
MAX_DATAGRAM = 65507


class SeqTracker:
    """Counts received / lost / reordered messages from their seq numbers."""

    def __init__(self):
        self.last_seq = 0
        self.received = 0
        self.lost = 0          # gaps in seq (may later turn out to be reordered)
        self.reordered = 0     # arrived after a newer message

    def accept(self, seq: int) -> bool:
        """True if this message is newer than everything seen so far."""
        self.received += 1
        if seq > self.last_seq:
            if self.last_seq and seq > self.last_seq + 1:
                self.lost += seq - self.last_seq - 1
            self.last_seq = seq
            return True
        self.reordered += 1
        if self.lost > 0:
            self.lost -= 1     # it was not lost after all, only late
        return False


def _disable_windows_udp_reset(sock: socket.socket) -> None:
    """Windows only: stop reporting ICMP "port unreachable" as ConnectionResetError.

    On Windows, when we send a datagram to a port where nobody listens any more (e.g. a
    controller that has just exited), the NEXT recvfrom() on this socket raises
    ConnectionResetError (WinError 10054). For UDP this means nothing - there is no
    connection - but it used to stop the reader thread for good, so the plant never
    heard a second controller. This switches that report off. Other systems don't have it.
    """
    if hasattr(socket, "SIO_UDP_CONNRESET"):
        try:
            sock.ioctl(socket.SIO_UDP_CONNRESET, False)
        except (OSError, ValueError):
            pass


class _UdpSocket:
    def __init__(self, sock: socket.socket):
        self._sock = sock
        _disable_windows_udp_reset(self._sock)
        self._sock.settimeout(RECV_TIMEOUT_S)
        self._rx = collections.deque()
        self._closed = threading.Event()
        self.peer = None
        self.bad_datagrams = 0
        self.sent = 0
        self.received = 0
        threading.Thread(target=self._reader, daemon=True).start()

    @property
    def connected(self) -> bool:
        return self.peer is not None

    def _reader(self) -> None:
        while not self._closed.is_set():
            try:
                data, addr = self._sock.recvfrom(MAX_DATAGRAM)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue      # Windows UDP quirk (see _disable_windows_udp_reset): harmless, keep reading
            except OSError:
                break         # the socket was closed
            msg = protocol.decode(data)
            if msg is None:
                self.bad_datagrams += 1
                continue
            self._on_peer(addr)
            self.received += 1
            self._rx.append(msg)

    def _on_peer(self, addr) -> None:
        pass

    def send(self, msg: dict) -> bool:
        if self.peer is None:
            return False
        try:
            self._sock.sendto(protocol.encode(msg), self.peer)
            self.sent += 1
            return True
        except OSError:
            return False

    def poll(self) -> list[dict]:
        out = []
        while self._rx:
            out.append(self._rx.popleft())
        return out

    def close(self) -> None:
        self._closed.set()
        try:
            self._sock.close()
        except OSError:
            pass


class UdpClientLink(_UdpSocket):
    """Controller side: sends to the plant's UDP port."""

    def __init__(self, host: str, port: int):
        super().__init__(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        self.peer = (host, port)


class UdpServerLink(_UdpSocket):
    """Plant side: binds the port and replies to whoever sent the last valid message."""

    def __init__(self, bind: str, port: int):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((bind, port))
        super().__init__(sock)

    def _on_peer(self, addr) -> None:
        self.peer = addr
