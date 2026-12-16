"""Networked controller (owner: P2).

Runs the PID at 100 Hz (Ts = 10 ms) against the remote plant over TCP or UDP
(network.protocol in config.yaml). Every tick it:

  1. takes the newest `state` received (older / out-of-order states are discarded),
  2. applies the stale-data rule:
       state age <= stale_timeout_ms   -> normal PID update
       stale_timeout_ms < age <= watchdog_ms -> PID runs on the last state, integrator FROZEN
       age > watchdog_ms (or no state yet)   -> u = 0 V (safe stop)
  3. sends a `cmd` (seq starts at 1) and logs one CSV row,
  4. sends `ui_telemetry` to the UI and applies any `ui_config` it received
     (mode, protocol, setpoint, delay_ms, jitter_ms, loss_percent - all live).

RTT is measured from seq/ack: when a state acknowledges a newer command for the first time,
rtt = arrival time of that state - send time of that command (same clock, so it also works
across two laptops). It includes up to one plant publish period (0-10 ms) of waiting.

    python controller/controller_client.py
    python controller/controller_client.py --protocol udp --delay-ms 40 --duration 5 --log logs/x.csv
"""
from __future__ import annotations

import argparse
import math
import signal
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.config import load_config
from common.logger import CsvLogger, default_log_path
from controller.pid import PID
from net import protocol
from net.impairment import ImpairedLink
from net.tcp_link import TcpClientLink
from net.udp_link import SeqTracker, UdpClientLink

LOG_FIELDS = ["t", "r", "omega", "theta", "u", "error", "rtt_ms", "state_age_ms", "stale",
              "watchdog", "sent", "received", "lost", "reordered", "mode", "protocol",
              "delay_ms", "jitter_ms", "loss_percent"]


class Controller:
    def __init__(self, cfg: dict, gains: dict | None = None, verbose: bool = True):
        self.cfg = cfg
        self.verbose = verbose
        c, n, imp = cfg["control"], cfg["network"], cfg["impairments"]
        self.ts = cfg["project"]["sample_time_s"]
        self.mode = c["mode"]
        self.protocol = n["protocol"]
        self.setpoints = {"speed": c["setpoint"]["speed_rad_s"], "position": c["setpoint"]["position_rad"]}
        self.step_time = c["step_time_s"]
        self.stale_s = n["stale_timeout_ms"] / 1000.0
        self.watchdog_s = n["watchdog_ms"] / 1000.0
        self.gains = {"speed": dict(c["speed_pid"]), "position": dict(c["position_pid"])}
        if gains:
            self.gains[self.mode] = gains
        self.pid = PID(**self.gains[self.mode], ts=self.ts, u_max=c["voltage_limit_v"], n=c["d_filter_n"])
        self.imp_params = {"delay_ms": imp["delay_ms"], "jitter_ms": imp["jitter_ms"],
                           "loss_percent": imp["loss_percent"]}

        self.cmd_seq = 0
        self.tele_seq = 0
        self.send_times: dict[int, float] = {}
        self.last_ack = 0
        self.rtt_ms = float("nan")
        self.running = True
        self.tracker = SeqTracker()     # kept across protocol switches: the plant's seq continues
        self._connect(self.protocol)
        self._open_ui_sockets()

    # ---- transport --------------------------------------------------------------
    def _connect(self, proto: str, wait: bool = True) -> None:
        n, imp = self.cfg["network"], self.cfg["impairments"]
        if proto == "tcp":
            raw = TcpClientLink(n["host"], n["tcp_port"], nodelay=n["tcp_nodelay"], wait=wait)
        elif proto == "udp":
            raw = UdpClientLink(n["host"], n["udp_port"])
        else:
            raise ValueError(f"unknown protocol '{proto}'")
        self.link = ImpairedLink(raw, proto, tcp_rto_ms=imp["tcp_rto_ms"], seed=imp["seed"],
                                 **self.imp_params)
        self.protocol = proto
        self.latest = None          # newest state message
        self.latest_rx = None       # its arrival time (perf_counter)
        if self.verbose:
            print(f"[controller] using {proto.upper()} to the plant "
                  f"({n['host']}:{n['tcp_port' if proto == 'tcp' else 'udp_port']})")

    def _switch_protocol(self, proto: str) -> None:
        if proto == self.protocol:
            return
        self.link.close()
        # wait=False: never block the control loop; TCP connects in the background.
        self._connect(proto, wait=False)   # cmd seq continues, so the plant does not reset

    def _open_ui_sockets(self) -> None:
        n = self.cfg["network"]
        self.ui_addr = (n["ui_host"], n["ui_port"])
        self.ui_out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.ui_in = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.ui_in.bind((n["bind"], n["ui_config_port"]))
            self.ui_in.setblocking(False)
        except OSError:
            if self.verbose:
                print(f"[controller] ui_config port {n['ui_config_port']} busy - live config disabled")
            self.ui_in.close()
            self.ui_in = None

    # ---- ui_config --------------------------------------------------------------
    def _apply_ui_config(self) -> None:
        if self.ui_in is None:
            return
        while True:
            try:
                data, _ = self.ui_in.recvfrom(65507)
            except (BlockingIOError, OSError):
                return
            msg = protocol.decode(data)
            if msg is None or msg["type"] != "ui_config":
                continue
            if "mode" in msg and msg["mode"] in ("speed", "position") and msg["mode"] != self.mode:
                self.mode = msg["mode"]
                self.pid.set_gains(**self.gains[self.mode])
                self.pid.reset()
            if "setpoint" in msg:
                self.setpoints[self.mode] = float(msg["setpoint"])
            imp = {k: msg[k] for k in ("delay_ms", "jitter_ms", "loss_percent") if k in msg}
            if imp:
                self.imp_params.update(imp)
                self.link.set_params(**imp)
            if "protocol" in msg and msg["protocol"] in ("tcp", "udp"):
                self._switch_protocol(msg["protocol"])
            if self.verbose:
                print(f"[controller] ui_config applied: { {k: v for k, v in msg.items() if k != 'type'} }")

    # ---- one control period -----------------------------------------------------
    def _read_states(self) -> None:
        for msg in self.link.poll():
            if msg.get("type") != "state":
                continue
            rx = msg.pop("_rx", None) or time.perf_counter()
            if int(msg["ack"]) > self.cmd_seq:
                continue                                   # answers a previous controller, not us
            if self.latest_rx is not None and rx - self.latest_rx > self.watchdog_s:
                self.tracker.last_seq = 0                  # plant may have restarted: its seq too
            if not self.tracker.accept(int(msg["seq"])):
                continue                                   # out of order -> discard
            self.latest, self.latest_rx = msg, rx
            ack = int(msg["ack"])
            if ack > self.last_ack:
                t_sent = self.send_times.get(ack)
                if t_sent is not None:
                    self.rtt_ms = (rx - t_sent) * 1000.0
                self.last_ack = ack
                for s in [s for s in self.send_times if s <= ack]:
                    del self.send_times[s]

    def step(self, t: float) -> dict:
        self._apply_ui_config()
        self._read_states()
        now = time.perf_counter()
        r = self.setpoints[self.mode] if t >= self.step_time else 0.0
        age = (now - self.latest_rx) if self.latest_rx is not None else math.inf
        stale = age > self.stale_s
        watchdog = age > self.watchdog_s
        if self.latest is None:
            y, omega, theta = 0.0, 0.0, 0.0
        else:
            omega, theta = float(self.latest["omega"]), float(self.latest["theta"])
            y = omega if self.mode == "speed" else theta
        if watchdog:
            u = 0.0                                        # no data: safe stop
            if self.latest is not None:
                self.pid.update(r, y, freeze_integrator=True)
        else:
            u = self.pid.update(r, y, freeze_integrator=stale)

        self.cmd_seq += 1
        self.send_times[self.cmd_seq] = time.perf_counter()
        self.link.send(protocol.make_cmd(self.cmd_seq, u, self.mode))

        row = {"t": t, "r": r, "omega": omega, "theta": theta, "u": u, "error": r - y,
               "rtt_ms": self.rtt_ms, "state_age_ms": min(age, 1e6) * 1000.0 if age != math.inf else -1.0,
               "stale": int(stale), "watchdog": int(watchdog), "sent": self.cmd_seq,
               "received": self.tracker.received, "lost": self.tracker.lost,
               "reordered": self.tracker.reordered, "mode": self.mode, "protocol": self.protocol,
               **self.imp_params}
        self.tele_seq += 1
        try:
            self.ui_out.sendto(protocol.encode(protocol.make_ui_telemetry(
                self.tele_seq, r=r, omega=omega, theta=theta, u=u, error=r - y,
                rtt_ms=None if math.isnan(self.rtt_ms) else self.rtt_ms,
                sent=self.cmd_seq, received=self.tracker.received, lost=self.tracker.lost,
                mode=self.mode, protocol=self.protocol, stale=bool(stale), **self.imp_params)),
                self.ui_addr)
        except OSError:
            pass
        return row

    # ---- main loop --------------------------------------------------------------
    def run(self, duration: float | None, log_path: Path | None) -> Path | None:
        log = CsvLogger(LOG_FIELDS, log_path) if log_path else None
        t0 = time.perf_counter()
        k = 0
        late = 0
        try:
            while self.running:
                t = k * self.ts
                if duration is not None and t >= duration:
                    break
                row = self.step(t)
                if log:
                    log.write(**row)
                if self.verbose and k % 100 == 0:
                    print(f"[controller] t={t:5.2f}s r={row['r']:.3f} omega={row['omega']:+.4f} "
                          f"theta={row['theta']:+.4f} u={row['u']:+6.2f}V rtt={row['rtt_ms']:.1f}ms "
                          f"lost={row['lost']} {'STALE' if row['stale'] else ''}")
                k += 1
                wait = t0 + k * self.ts - time.perf_counter()
                if wait > 0:
                    time.sleep(wait)
                else:
                    late += 1
        finally:
            for _ in range(3):                       # leave the motor at 0 V
                self.cmd_seq += 1
                self.link.send(protocol.make_cmd(self.cmd_seq, 0.0, self.mode))
            time.sleep(0.05 + self.imp_params["delay_ms"] / 2000.0)
            self.close()
            if log:
                log.close()
        if self.verbose and late:
            print(f"[controller] {late} of {k} ticks started late")
        return log.path if log else None

    def close(self) -> None:
        self.link.close()
        self.ui_out.close()
        if self.ui_in is not None:
            self.ui_in.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--protocol", choices=["tcp", "udp"])
    ap.add_argument("--mode", choices=["speed", "position"])
    ap.add_argument("--setpoint", type=float)
    ap.add_argument("--delay-ms", type=float)
    ap.add_argument("--jitter-ms", type=float)
    ap.add_argument("--loss", type=float, help="loss percent")
    ap.add_argument("--gains", help="KP,KI,KD for the active mode (default from config.yaml)")
    ap.add_argument("--duration", type=float, help="seconds (default: run until Ctrl+C)")
    ap.add_argument("--log", help="CSV path (default: logs/run_<time>.csv)")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    args = ap.parse_args()

    over = list(args.set)
    for flag, key in ((args.protocol, "network.protocol"), (args.mode, "control.mode"),
                      (args.delay_ms, "impairments.delay_ms"), (args.jitter_ms, "impairments.jitter_ms"),
                      (args.loss, "impairments.loss_percent")):
        if flag is not None:
            over.append(f"{key}={flag}")
    cfg = load_config(overrides=over)
    if args.setpoint is not None:
        key = "speed_rad_s" if cfg["control"]["mode"] == "speed" else "position_rad"
        cfg["control"]["setpoint"][key] = args.setpoint
    gains = None
    if args.gains:
        kp, ki, kd = (float(x) for x in args.gains.split(","))
        gains = {"kp": kp, "ki": ki, "kd": kd}

    ctrl = Controller(cfg, gains, verbose=not args.quiet)

    def stop(*_):
        ctrl.running = False
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    log_path = None if args.no_log else Path(args.log) if args.log else default_log_path(cfg)
    path = ctrl.run(args.duration, log_path)
    if path and not args.quiet:
        from analysis.metrics import run_metrics
        try:
            m = run_metrics(path)
            print("[controller] " + ", ".join(f"{k}={v:.4g}" if isinstance(v, float) else f"{k}={v}"
                                               for k, v in m.items()))
        except ValueError:
            pass
        print(f"[controller] log saved to {path}")


if __name__ == "__main__":
    main()
