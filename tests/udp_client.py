#!/usr/bin/env python3
"""Simple UDP echo client for P4 / Milestone 1."""

import argparse
import socket
import time


def main():
    parser = argparse.ArgumentParser(description="UDP Echo Client")
    parser.add_argument("--server", required=True,
                        help="IPv4 address of the computer running udp_server.py")
    parser.add_argument("--port", type=int, default=5005)
    parser.add_argument("--message", default="Hello from P4 UDP Client")
    parser.add_argument("--timeout", type=float, default=3.0,
                        help="Seconds to wait for the echo reply")
    args = parser.parse_args()

    payload = args.message.encode("utf-8")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(args.timeout)

    try:
        start = time.perf_counter()
        sock.sendto(payload, (args.server, args.port))
        print(f"[CLIENT] Sent to {args.server}:{args.port}: {args.message}")

        try:
            reply, server_address = sock.recvfrom(4096)
            elapsed_ms = (time.perf_counter() - start) * 1000
            decoded_reply = reply.decode("utf-8", errors="replace")
            print(f"[CLIENT] Reply received from {server_address}: {decoded_reply}")
            print(f"[CLIENT] Round-trip time (RTT): {elapsed_ms:.2f} ms")

            if reply == payload:
                print("[RESULT] PASS: Echo reply matches the sent message.")
            else:
                print("[RESULT] FAIL: Reply received, but its content is different.")
        except socket.timeout:
            print("[RESULT] TIMEOUT: No reply received.")
            print("Check the server, IP address, UDP port, Wi-Fi/network, and firewall.")
    finally:
        sock.close()


if __name__ == "__main__":
    main()
