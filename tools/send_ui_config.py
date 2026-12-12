"""Send one ui_config message to a running controller (owner: P6; for testing and the demo).

Does what P5's sliders do, from the terminal:
    python tools/send_ui_config.py --delay-ms 80          # watch the loop start to oscillate
    python tools/send_ui_config.py --delay-ms 0 --loss 10
    python tools/send_ui_config.py --protocol udp
    python tools/send_ui_config.py --mode position --setpoint 1.0
"""
from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import load_config
from net import protocol


def send_ui_config(cfg: dict, host: str | None = None, **fields) -> dict:
    msg = protocol.make_ui_config(int(time.time() * 1000) % 2_000_000_000, **fields)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(protocol.encode(msg), (host or cfg["network"]["host"], cfg["network"]["ui_config_port"]))
    return msg


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--controller-host", default="127.0.0.1", help="IP of the controller laptop")
    ap.add_argument("--mode", choices=["speed", "position"])
    ap.add_argument("--protocol", choices=["tcp", "udp"])
    ap.add_argument("--setpoint", type=float)
    ap.add_argument("--delay-ms", type=float, dest="delay_ms")
    ap.add_argument("--jitter-ms", type=float, dest="jitter_ms")
    ap.add_argument("--loss", type=float, dest="loss_percent")
    args = ap.parse_args()
    fields = {k: v for k, v in vars(args).items() if k != "controller_host" and v is not None}
    if not fields:
        ap.error("give at least one setting")
    print("sent", send_ui_config(load_config(), args.controller_host, **fields))


if __name__ == "__main__":
    main()
