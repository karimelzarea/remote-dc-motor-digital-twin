"""Print live ui_telemetry from the controller (owner: P6; QA check that the UI feed works).

Listens where the UI would (network.ui_port) and prints 5 lines per second plus the
message rate. Do not run it at the same time as the real UI on the same laptop.

    python tools/telemetry_monitor.py
"""
from __future__ import annotations

import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import load_config
from net import protocol


def main() -> None:
    cfg = load_config(overrides=sys.argv[1:])
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", cfg["network"]["ui_port"]))
    s.settimeout(1.0)
    print(f"listening for ui_telemetry on UDP :{cfg['network']['ui_port']} (Ctrl+C to stop)")
    n, t_print, latest = 0, time.monotonic(), None
    try:
        while True:
            try:
                data, _ = s.recvfrom(65507)
                msg = protocol.decode(data)
                if msg and msg["type"] == "ui_telemetry":
                    latest, n = msg, n + 1
            except socket.timeout:
                print("... no telemetry")
            now = time.monotonic()
            if latest and now - t_print >= 0.2:
                rate = n / (now - t_print)
                rtt = latest.get("rtt_ms")
                print(f"{rate:5.0f} msg/s  r={latest['r']:.3f} omega={latest['omega']:+.4f} "
                      f"theta={latest['theta']:+.3f} u={latest['u']:+6.2f} "
                      f"rtt={rtt if rtt is None else round(rtt, 1)} lost={latest['lost']} "
                      f"[{latest.get('protocol', '?')}, {latest.get('mode', '?')}, "
                      f"delay={latest.get('delay_ms', 0)} ms]")
                n, t_print = 0, now
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
