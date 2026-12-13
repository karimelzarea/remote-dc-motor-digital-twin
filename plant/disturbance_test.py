"""P1 - Milestone 4: open-loop test of the plant's load-torque disturbance.

Sends a CONSTANT voltage to plant_server.py over UDP (100 commands per second), records the
state messages that come back, and compares the speed before and after the load step with theory.
Uses only Python's standard library, so it does not depend on anyone's link code.

How to run (two terminals, both in the repo's main folder):
  1) python plant/plant_server.py --load-step 3.0,0.005
  2) python plant/disturbance_test.py --port <udp_port from config.yaml>

Theory (steady state, constant voltage V, load torque T_L):
  0 = K (V - K w) / R - b w - T_L   =>   w = (K V / R - T_L) / (b + K^2 / R)
  With V = 1 V:  no load -> w = 0.0999 rad/s,  T_L = 0.005 N m -> w = 0.0500 rad/s
"""
import argparse
import csv
import json
import socket
import time
from pathlib import Path

# Motor parameters (same as config.yaml / the validated model)
J, b, K, R = 0.01, 0.1, 0.01, 1.0


def w_steady(V, TL):
    """Theoretical steady-state speed for a constant voltage V and load torque TL."""
    return (K * V / R - TL) / (b + K * K / R)


parser = argparse.ArgumentParser(description="Open-loop load-disturbance test for plant_server.py")
parser.add_argument("--host", default="127.0.0.1", help="IP of the laptop running the plant")
parser.add_argument("--port", type=int, required=True, help="the plant's UDP port (udp_port in config.yaml)")
parser.add_argument("--volts", type=float, default=1.0, help="constant voltage to apply")
parser.add_argument("--seconds", type=float, default=7.0, help="how long to run")
parser.add_argument("--load-time", type=float, default=3.0, help="T used in --load-step on the plant")
parser.add_argument("--torque", type=float, default=0.005, help="TORQUE used in --load-step on the plant")
args = parser.parse_args()

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 0))
sock.setblocking(False)
plant = (args.host, args.port)

rows = []
seq = 0
t0 = time.perf_counter()
next_send = 0.0
while True:
    now = time.perf_counter() - t0
    if now >= args.seconds:
        break
    if now >= next_send:                       # one command every 10 ms
        seq += 1
        cmd = {"type": "cmd", "seq": seq, "t_send": time.time(), "u": args.volts, "mode": "speed"}
        sock.sendto(json.dumps(cmd).encode("utf-8"), plant)
        next_send += 0.01
    while True:                                 # read every state that has arrived
        try:
            data, _ = sock.recvfrom(65535)
        except (BlockingIOError, ConnectionResetError):
            break
        try:
            msg = json.loads(data.decode("utf-8"))
        except ValueError:
            continue
        if msg.get("type") == "state":
            rows.append([round(now, 3), msg["omega"], msg["theta"], msg["i"], msg["seq"], msg["ack"]])
    time.sleep(0.0005)
sock.close()

if not rows:
    print("FAIL: no state messages received. Is plant_server.py running, and is --port its UDP port?")
    raise SystemExit(1)

# Save the data for the report
out = Path(__file__).resolve().parent.parent / "logs"
out.mkdir(exist_ok=True)
path = out / f"disturbance_test_{time.strftime('%Y%m%d_%H%M%S')}.csv"
with open(path, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["t_client", "omega", "theta", "i", "state_seq", "ack"])
    w.writerows(rows)


def mean_omega(t_from, t_to):
    vals = [r[1] for r in rows if t_from <= r[0] < t_to]
    return sum(vals) / len(vals) if vals else float("nan")


# The run starts at the first command, so "load time" is measured from t = 0 here too.
# Average over the last 0.3 s before the load step, and over the last 0.3 s of the run.
before = mean_omega(args.load_time - 0.3, args.load_time)
after = mean_omega(args.seconds - 0.3, args.seconds)
th_before = w_steady(args.volts, 0.0)
th_after = w_steady(args.volts, args.torque)

print(f"states received: {len(rows)}   (log saved: {path})")
print(f"speed before load: measured {before:.4f} rad/s   theory {th_before:.4f} rad/s")
print(f"speed after  load: measured {after:.4f} rad/s   theory {th_after:.4f} rad/s")
ok = abs(before - th_before) < 0.005 and abs(after - th_after) < 0.005
print("RESULT:", "PASS - the disturbance matches the theory" if ok else
      "CHECK - see notes (the speed may not have settled, or the plant used another torque/time)")
