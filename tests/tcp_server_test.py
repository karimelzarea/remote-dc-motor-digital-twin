"""Simple one-client TCP echo server for Milestone 1."""
import argparse
import socket
from net.protocol import TCPFrameDecoder, encode_message, ProtocolError


def main() -> None:
    parser = argparse.ArgumentParser(description="P3 TCP echo server")
    parser.add_argument("--host", default="0.0.0.0", help="Listening interface")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((args.host, args.port))
        server.listen(1)
        server.settimeout(1.0)
        print(f"Listening on {args.host}:{args.port} ...", flush=True)
        try:
            while True:
                try:
                    conn, addr = server.accept()
                    break
                except socket.timeout:
                    continue
            with conn:
                conn.settimeout(15)
                print(f"Connected: {addr}", flush=True)
                decoder = TCPFrameDecoder()
                try:
                    while True:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        for message in decoder.feed(chunk):
                            print(f"Received: {message}", flush=True)
                            conn.sendall(encode_message(message))
                except (OSError, ProtocolError) as exc:
                    print(f"Connection finished: {exc}", flush=True)
        except KeyboardInterrupt:
            print("Server stopped.", flush=True)
            return
    print("Server closed.")


if __name__ == "__main__":
    main()
