"""Fake plant / echo server for link testing (owner: P6, MS2).

Lets P3 (TCP), P4 (UDP) and P5 (UI) test without the real plant. It answers EVERY `cmd`
immediately with a `state` whose ack = that cmd's seq, and a fake speed that follows u
through a first-order lag (omega -> 0.1 * u with a 0.1 s time constant).

    python tools/fake_plant.py                 # TCP 5010 and UDP 5001 from config.yaml
    python tools/fake_plant.py --echo-only     # state carries u back in 'omega' unchanged
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import load_config
from net import protocol
from net.tcp_link import TcpServerLink
from net.udp_link import UdpServerLink


def serve(cfg: dict, duration: float | None = None, echo_only: bool = False, verbose: bool = True) -> None:
    n = cfg["network"]
    links = {"tcp": TcpServerLink(n["bind"], n["tcp_port"], n["tcp_nodelay"]),
             "udp": UdpServerLink(n["bind"], n["udp_port"])}
    if verbose:
        print(f"[fake plant] TCP :{n['tcp_port']}  UDP :{n['udp_port']}  (Ctrl+C to stop)")
    omega, theta, seq, t_last = 0.0, 0.0, 0, time.perf_counter()
    t_end = None if duration is None else time.perf_counter() + duration
    count = 0
    try:
        while t_end is None or time.perf_counter() < t_end:
            for link in links.values():
                for msg in link.poll():
                    if msg["type"] != "cmd":
                        continue
                    now = time.perf_counter()
                    dt, t_last = now - t_last, now
                    if echo_only:
                        omega = float(msg["u"])
                    else:
                        a = min(1.0, dt / 0.1)
                        omega += a * (0.1 * float(msg["u"]) - omega)
                        theta += omega * dt
                    seq += 1
                    link.send(protocol.make_state(seq, omega, theta, 0.0, int(msg["seq"])))
                    count += 1
                    if verbose and count % 500 == 0:
                        print(f"[fake plant] {count} commands answered")
            time.sleep(0.0002)
    except KeyboardInterrupt:
        pass
    finally:
        for link in links.values():
            link.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--duration", type=float)
    ap.add_argument("--echo-only", action="store_true")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    args = ap.parse_args()
    serve(load_config(overrides=args.set), args.duration, args.echo_only)


if __name__ == "__main__":
    main()
