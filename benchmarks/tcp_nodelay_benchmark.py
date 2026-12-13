"""TCP_NODELAY ON vs OFF: round-trip time of small newline-JSON messages (P3, Milestone 3).

Self-contained: uses only Python's standard library (socket, json), so it works with
whatever version of net/ is in the repo. The messages have the same format and size as
the project's real commands: {"type":"cmd","seq":...,"t_send":...,"u":...,"mode":"speed"} + "\n".

What TCP_NODELAY does: with it OFF, TCP may hold back a small message (Nagle's algorithm)
to combine it with the next one, which can add delay. With it ON, each message is sent at once.

1) Same laptop (quick check):
       python benchmarks/tcp_nodelay_benchmark.py
2) Real network (two laptops) - use this one for the report:
       laptop A:  python benchmarks/tcp_nodelay_benchmark.py --serve
       laptop B:  python benchmarks/tcp_nodelay_benchmark.py --host <IP of laptop A>
"""
from __future__ import annotations

import argparse
import json
import socket
import statistics
import threading
import time

DEFAULT_PORT = 5099


# --------------------------------------------------------------------------- helpers
def set_nodelay(sock: socket.socket, enabled: bool) -> None:
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1 if enabled else 0)


def send_json(sock: socket.socket, message: dict) -> None:
    sock.sendall((json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8"))


def recv_line(sock: socket.socket, buffer: bytearray) -> bytes:
    """Return one complete line. TCP is a byte stream, so we collect until '\\n'."""
    while b"\n" not in buffer:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("peer closed the connection")
        buffer.extend(chunk)
    line, _, rest = bytes(buffer).partition(b"\n")
    buffer[:] = rest
    return line


# --------------------------------------------------------------------------- echo server
def echo_connection(conn: socket.socket) -> None:
    """Send every line straight back. The client says (in a hello line) which setting to use."""
    buffer = bytearray()
    with conn:
        try:
            hello = json.loads(recv_line(conn, buffer))
            set_nodelay(conn, bool(hello.get("nodelay", True)))
            while True:
                line = recv_line(conn, buffer)
                conn.sendall(line + b"\n")
        except (ConnectionError, OSError, ValueError):
            pass


def serve(host: str, port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind((host, port))
        server.listen(2)
        server.settimeout(1.0)               # so Ctrl+C works on Windows
        print(f"[ECHO] Listening on {host}:{port}  (Ctrl+C to stop)")
        try:
            while True:
                try:
                    conn, addr = server.accept()
                except socket.timeout:
                    continue
                print(f"[ECHO] Client {addr}")
                threading.Thread(target=echo_connection, args=(conn,), daemon=True).start()
        except KeyboardInterrupt:
            print("\n[ECHO] Stopped.")


# --------------------------------------------------------------------------- client
def run_case(host: str, port: int, nodelay: bool, samples: int, rate_hz: float) -> list[float]:
    """Send `samples` commands at `rate_hz`; return each round-trip time in ms."""
    sock = socket.create_connection((host, port), timeout=2.0)
    set_nodelay(sock, nodelay)
    buffer = bytearray()
    rtts: list[float] = []
    try:
        send_json(sock, {"hello": True, "nodelay": nodelay})   # server uses the same setting
        period = 1.0 / rate_hz
        next_tick = time.perf_counter()
        for seq in range(1, samples + 1):
            next_tick += period
            sent = time.perf_counter()
            send_json(sock, {"type": "cmd", "seq": seq, "t_send": sent, "u": 1.0, "mode": "speed"})
            reply = json.loads(recv_line(sock, buffer))
            rtts.append((time.perf_counter() - sent) * 1000.0)
            if reply.get("seq") != seq:
                raise RuntimeError(f"echo mismatch: sent seq {seq}, got {reply.get('seq')}")
            wait = next_tick - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
    finally:
        sock.close()
    return rtts


def describe(label: str, values: list[float]) -> None:
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))]
    print(f"{label:16s} n={len(values):4d}  mean={statistics.mean(values):7.3f} ms  "
          f"median={statistics.median(values):7.3f} ms  p95={p95:7.3f} ms  "
          f"min={min(values):7.3f} ms  max={max(values):7.3f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description="TCP_NODELAY ON/OFF round-trip benchmark")
    parser.add_argument("--serve", action="store_true", help="run only the echo server (laptop A)")
    parser.add_argument("--host", default=None, help="IP of the echo server (laptop A)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--samples", type=int, default=300)
    parser.add_argument("--rate-hz", type=float, default=100.0)
    args = parser.parse_args()
    if args.samples < 2 or args.rate_hz <= 0:
        parser.error("samples must be >= 2 and rate-hz must be positive")

    if args.serve:
        serve("0.0.0.0", args.port)
        return

    host = args.host
    if host is None:                        # same-laptop mode: start a local echo server
        host = "127.0.0.1"
        threading.Thread(target=serve, args=(host, args.port), daemon=True).start()
        time.sleep(0.3)
        where = "same laptop (loopback) - quick check only, not for the report"
    else:
        where = f"network, echo server at {host}"

    print(f"TCP_NODELAY benchmark: {args.samples} messages at {args.rate_hz:g} Hz, {where}")
    for enabled in (True, False):
        describe(f"TCP_NODELAY={'ON' if enabled else 'OFF'}",
                 run_case(host, args.port, enabled, args.samples, args.rate_hz))


if __name__ == "__main__":
    main()
