"""MS2: local closed loop in ONE process, no network (owner: P2).

The PID runs every Ts = 10 ms and holds its output (zero-order hold) while P1's motor
model integrates every h = 1 ms. An optional pure delay (round trip, split half on the
command path and half on the measurement path) lets us predict what the networked loop
should do, without sockets and without waiting for real time.

    python controller/local_loop.py                      # speed step, plot
    python controller/local_loop.py --mode position
    python controller/local_loop.py --delay-ms 80 --csv logs/local_80ms.csv

simulate() is also used by the tests and by the delay-margin analysis.
"""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from common.config import load_config
from controller.pid import PID
from plant.motor_model import MotorModel


def make_motor(cfg: dict) -> MotorModel:
    m = cfg["motor"]
    return MotorModel(J=m["inertia"], b=m["friction"], K=m["torque_constant"],
                      R=m["armature_resistance"], L=m["armature_inductance"],
                      V_max=cfg["control"]["voltage_limit_v"])


def make_pid(cfg: dict, mode: str, gains: dict | None = None) -> PID:
    c = cfg["control"]
    g = gains or c["speed_pid" if mode == "speed" else "position_pid"]
    return PID(g["kp"], g["ki"], g["kd"], ts=cfg["project"]["sample_time_s"],
               u_max=c["voltage_limit_v"], n=c["d_filter_n"])


def simulate(cfg: dict, mode: str | None = None, duration: float = 5.0,
             delay_ms: float = 0.0, setpoint: float | None = None,
             gains: dict | None = None, load_torque: tuple[float, float] | None = None) -> dict:
    """Run the local loop as fast as possible. Returns arrays sampled every Ts.

    load_torque = (t_start, torque [N m]) adds a load step (disturbance) to the motor.
    """
    mode = mode or cfg["control"]["mode"]
    ts = cfg["project"]["sample_time_s"]
    h = cfg["project"]["plant_step_s"]
    steps_per_ts = int(round(ts / h))
    step_t = cfg["control"]["step_time_s"]
    if setpoint is None:
        sp = cfg["control"]["setpoint"]
        setpoint = sp["speed_rad_s"] if mode == "speed" else sp["position_rad"]

    motor = make_motor(cfg)
    pid = make_pid(cfg, mode, gains)
    integrate = motor.step_rk4 if cfg["motor"]["integrator"] == "rk4" else motor.step_euler
    J = cfg["motor"]["inertia"]

    # one-way delays in plant steps (h), FIFO buffers
    d_steps = int(round(delay_ms / 2.0 / 1000.0 / h))
    meas_buf = collections.deque([(0.0, 0.0)] * d_steps)   # (omega, theta) on the way back
    cmd_buf = collections.deque([0.0] * d_steps)           # u on the way out

    n_steps = int(round(duration / h))
    out = {k: [] for k in ("t", "r", "omega", "theta", "u", "error")}
    u_cmd = 0.0
    for k in range(n_steps):
        t = k * h
        meas_buf.append((motor.omega, motor.theta))
        omega_seen, theta_seen = meas_buf.popleft()
        if k % steps_per_ts == 0:
            r = setpoint if t >= step_t else 0.0
            y = omega_seen if mode == "speed" else theta_seen
            u_cmd = pid.update(r, y)
            out["t"].append(t); out["r"].append(r)
            out["omega"].append(omega_seen); out["theta"].append(theta_seen)
            out["u"].append(u_cmd); out["error"].append(r - y)
        cmd_buf.append(u_cmd)
        u_applied = cmd_buf.popleft()
        if load_torque and t >= load_torque[0]:
            motor.x[1] -= h * load_torque[1] / J          # extra load torque on the shaft
        integrate(u_applied, h)
    return {k: np.asarray(v) for k, v in out.items()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["speed", "position"])
    ap.add_argument("--delay-ms", type=float, default=0.0)
    ap.add_argument("--duration", type=float, default=5.0)
    ap.add_argument("--setpoint", type=float)
    ap.add_argument("--csv", help="also save the run as CSV")
    ap.add_argument("--no-plot", action="store_true")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    args = ap.parse_args()

    cfg = load_config(overrides=args.set)
    mode = args.mode or cfg["control"]["mode"]
    res = simulate(cfg, mode, args.duration, args.delay_ms, args.setpoint)

    from analysis.metrics import step_metrics
    y = res["omega"] if mode == "speed" else res["theta"]
    m = step_metrics(res["t"], y, res["u"], res["r"])
    print(f"local loop, {mode}, delay {args.delay_ms:g} ms: " +
          ", ".join(f"{k}={v:.4g}" if isinstance(v, float) else f"{k}={v}" for k, v in m.items()))

    if args.csv:
        Path(args.csv).parent.mkdir(parents=True, exist_ok=True)
        np.savetxt(args.csv, np.column_stack([res[k] for k in ("t", "r", "omega", "theta", "u", "error")]),
                   delimiter=",", header="t,r,omega,theta,u,error", comments="")
    if not args.no_plot:
        import matplotlib.pyplot as plt
        fig, (a1, a2) = plt.subplots(2, 1, sharex=True, figsize=(7, 5))
        a1.plot(res["t"], res["r"], "k--", label="setpoint")
        a1.plot(res["t"], y, label=mode)
        a1.set_ylabel("rad/s" if mode == "speed" else "rad"); a1.legend(); a1.grid(True)
        a2.plot(res["t"], res["u"]); a2.set_ylabel("u [V]"); a2.set_xlabel("t [s]"); a2.grid(True)
        fig.suptitle(f"Local loop ({mode}, delay {args.delay_ms:g} ms)")
        plt.show()


if __name__ == "__main__":
    main()
