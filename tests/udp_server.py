#!/usr/bin/env python3
"""Simple UDP echo server for P4 / Milestone 1."""

import argparse
import socket
from datetime import datetime


def main():
    parser = argparse.ArgumentParser(description="UDP Echo Server")
    parser.add_argument("--host", default="0.0.0.0",
                        help="Interface to bind to (default: all interfaces)")
    parser.add_argument("--port", type=int, default=5005)
    args = parser.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.host, args.port))
    sock.settimeout(1.0)   # wake up every second so Ctrl+C works on Windows

    print(f"[SERVER] Listening on {args.host}:{args.port}")
    print("[SERVER] Press Ctrl+C to stop.")

    try:
        while True:
            try:
                data, client_address = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue   # Windows quirk: a client closed before our echo arrived - harmless
            message = data.decode("utf-8", errors="replace")
            timestamp = datetime.now().strftime("%H:%M:%S")
            print(f"[{timestamp}] Received from {client_address}: {message}")

            # Echo the exact bytes back to the sender.
            sock.sendto(data, client_address)
            print(f"[{timestamp}] Echoed {len(data)} bytes to {client_address}")
    except KeyboardInterrupt:
        print("\n[SERVER] Stopping.")
    finally:
        sock.close()


if __name__ == "__main__":
    main()
