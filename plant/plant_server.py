"""Real-time plant server (owner: P1; this version written by P6 for integration).

Runs P1's MotorModel in real time (h = 1 ms) and listens on TCP and UDP at the same time,
so the controller can use either transport (or switch while running).

  * receives `cmd` messages and applies u with a zero-order hold until the next one
  * discards commands older than the newest one applied (UDP can reorder)
  * publishes `state` every Ts = 10 ms (100 Hz) on the transport that sent the last command,
    with ack = seq of the last command applied (0 = none yet)
  * watchdog: no command for watchdog_ms -> u = 0 V
  * a command with seq = 1 starts a new run: the motor is reset to rest
  * --load-step T,TORQUE adds a load torque step at T seconds (disturbance demo)

    python plant/plant_server.py
    python plant/plant_server.py --load-step 3.0,0.02
"""
from __future__ import annotations

import argparse
import signal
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
from plant.motor_model import MotorModel


class PlantServer:
    def __init__(self, cfg: dict, load_step: tuple[float, float] | None = None, verbose=True):
        self.cfg = cfg
        n, m = cfg["network"], cfg["motor"]
        self.h = cfg["project"]["plant_step_s"]
        self.steps_per_pub = int(round(cfg["project"]["sample_time_s"] / self.h))
        self.watchdog_s = n["watchdog_ms"] / 1000.0
        self.load_step = load_step
        self.verbose = verbose
        self.params = dict(J=m["inertia"], b=m["friction"], K=m["torque_constant"],
                           R=m["armature_resistance"], L=m["armature_inductance"],
                           V_max=cfg["control"]["voltage_limit_v"])
        self.rk4 = m["integrator"] == "rk4"
        self.links = {"tcp": TcpServerLink(n["bind"], n["tcp_port"], n["tcp_nodelay"]),
                      "udp": UdpServerLink(n["bind"], n["udp_port"])}
        self.running = True
        self.reset()

    def reset(self) -> None:
        self.motor = MotorModel(**self.params)
        self.u = 0.0
        self.last_cmd_seq = 0
        self.last_cmd_time = None
        self.active = None           # transport of the last command
        self.state_seq = 0
        self.sim_t = 0.0
        self.run_t0 = None           # sim time when the current run started

    def _read_commands(self, now: float) -> None:
        for name, link in self.links.items():
            for msg in link.poll():
                if msg.get("type") != "cmd":
                    continue
                seq = int(msg["seq"])
                if seq == 1 and self.last_cmd_seq != 0:
                    silent = (self.last_cmd_time is None
                              or now - self.last_cmd_time > self.watchdog_s)
                    if not silent:
                        continue      # a late, reordered seq-1 packet from this run: ignore it
                    if self.verbose:
                        print("[plant] seq 1 received -> new run, motor reset")
                    self.reset()
                if seq <= self.last_cmd_seq:
                    continue                      # old / duplicated command
                if seq <= self.last_cmd_seq:
                    continue                      # old / duplicated command
                self.last_cmd_seq = seq
                self.u = float(msg["u"])
                self.last_cmd_time = now
                if self.active != name and self.verbose:
                    print(f"[plant] commands now arriving over {name.upper()}")
                self.active = name
                if self.run_t0 is None:
                    self.run_t0 = self.sim_t

    def _publish(self) -> None:
        if self.active is None:
            return
        self.state_seq += 1
        m = self.motor
        self.links[self.active].send(protocol.make_state(
            self.state_seq, m.omega, m.theta, m.i, self.last_cmd_seq))

    def run(self, duration: float | None = None) -> None:
        n = self.cfg["network"]
        if self.verbose:
            print(f"[plant] listening TCP {n['bind']}:{n['tcp_port']} and UDP {n['bind']}:{n['udp_port']}"
                  f"  (h = {self.h * 1000:g} ms, state every {self.steps_per_pub} steps)")
        J = self.params["J"]
        t0 = time.perf_counter()
        k = 0
        while self.running:
            real_t = time.perf_counter() - t0
            if duration is not None and real_t > duration:
                break
            while (k + 1) * self.h <= real_t:            # catch up with the wall clock
                now = time.perf_counter()
                self._read_commands(now)
                if self.last_cmd_time is not None and now - self.last_cmd_time > self.watchdog_s:
                    self.u = 0.0                           # watchdog: controller silent
                if (self.load_step and self.run_t0 is not None
                        and self.sim_t - self.run_t0 >= self.load_step[0]):
                    self.motor.x[1] -= self.h * self.load_step[1] / J
                if self.rk4:
                    self.motor.step_rk4(self.u, self.h)
                else:
                    self.motor.step_euler(self.u, self.h)
                k += 1
                self.sim_t = k * self.h
                if k % self.steps_per_pub == 0:
                    self._publish()
            time.sleep(0.0002)
        self.close()

    def close(self) -> None:
        for link in self.links.values():
            link.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--duration", type=float, help="stop after this many seconds")
    ap.add_argument("--load-step", help="T,TORQUE: load torque step [N m] at T s after the run starts")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    args = ap.parse_args()
    cfg = load_config(overrides=args.set)
    load = tuple(float(x) for x in args.load_step.split(",")) if args.load_step else None
    server = PlantServer(cfg, load, verbose=not args.quiet)

    def stop(*_):
        server.running = False
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    server.run(args.duration)
    if not args.quiet:
        print("[plant] stopped")


if __name__ == "__main__":
    main()
