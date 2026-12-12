"""Delay-margin analysis for the speed and position loops (owner: P2).

Repeats the MS1 MATLAB check (matlab/delay_margin_check.m) in Python, then corrects the
prediction step by step for what the real implementation adds:

  1. ideal continuous PID (MATLAB pid(100,200,10))         -> tau_max = PM / wc
  2. + derivative filter N (needed in a real controller)    -> less phase margin
  3. + sampling, rule of thumb: a zero-order hold behaves like ~Ts/2 of delay
  4. + sampling, exact: ZOH-discretised plant and the discrete PID exactly as coded in
     pid.py (forward-Euler I, backward-Euler filtered D) -> discrete phase margin
  5. local-loop simulation (discrete PID, ZOH, 1 ms plant, saturation): smallest
     round-trip delay at which the oscillation no longer dies out.

Writes analysis/results/delay_margin.json and docs/report/figures/fig_bode_margin.png.

    python controller/delay_margin.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np

from common.config import load_config
from controller.local_loop import simulate

W = np.logspace(-2, 3, 200_000)


def plant_frf(cfg: dict, w: np.ndarray, position: bool) -> np.ndarray:
    m = cfg["motor"]
    J, b, K, R, L = (m[k] for k in ("inertia", "friction", "torque_constant",
                                     "armature_resistance", "armature_inductance"))
    s = 1j * w
    G = K / ((J * s + b) * (L * s + R) + K * K)        # voltage -> speed
    return G / s if position else G


def pid_frf(g: dict, w: np.ndarray, n: float | None) -> np.ndarray:
    s = 1j * w
    d = g["kd"] * s * (n / (s + n) if n else 1.0)
    return g["kp"] + g["ki"] / s + d


def margins(L: np.ndarray, w: np.ndarray) -> dict:
    mag = np.abs(L)
    idx = np.flatnonzero(np.diff(np.sign(mag - 1.0)))
    if len(idx) == 0:
        return {"wc": float("nan"), "pm_deg": float("nan"), "tau_ms": float("nan")}
    i = idx[-1]                                    # last (highest) gain crossover
    pm = (np.degrees(np.angle(L[i])) + 180.0 + 180.0) % 360.0 - 180.0
    wc = float(w[i])
    return {"wc": wc, "pm_deg": float(pm), "tau_ms": float(np.radians(pm) / wc * 1000.0)}


def discrete_margins(cfg: dict, mode: str) -> dict:
    """Exact sampled-data loop: ZOH plant at Ts and the PID exactly as in pid.py."""
    from scipy import signal
    m, c = cfg["motor"], cfg["control"]
    J, b, K, R, L = (m[k] for k in ("inertia", "friction", "torque_constant",
                                     "armature_resistance", "armature_inductance"))
    ts = cfg["project"]["sample_time_s"]
    A = np.array([[0, 1, 0], [0, -b / J, K / J], [0, -K / L, -R / L]])
    B = np.array([[0], [0], [1 / L]])
    C = np.array([[0, 1, 0]]) if mode == "speed" else np.array([[1, 0, 0]])
    Ad, Bd, Cd, _, _ = signal.cont2discrete((A, B, C, np.zeros((1, 1))), ts, "zoh")
    w = np.logspace(-2, np.log10(0.999 * np.pi / ts), 50_000)
    zi = np.exp(-1j * w * ts)                                   # z^-1
    G = np.array([(Cd @ np.linalg.solve(np.eye(3) / q - Ad, Bd))[0, 0] for q in zi])
    g, n = c["speed_pid" if mode == "speed" else "position_pid"], c["d_filter_n"]
    Cz = g["kp"] + g["ki"] * ts * zi / (1 - zi) + g["kd"] * n * (1 - zi) / (1 + n * ts - zi)
    return margins(Cz * G, w)


def oscillation_persists(res: dict, mode: str) -> bool:
    """True if the oscillation in the last third of the run is NOT smaller than in the
    middle third (and is not negligibly small)."""
    y = res["omega"] if mode == "speed" else res["theta"]
    e, t = y - res["r"], res["t"]
    T = t[-1]
    mid = np.ptp(e[(t > T / 3) & (t <= 2 * T / 3)])
    last = np.ptp(e[t > 2 * T / 3])
    return last > 0.002 * abs(res["r"][-1]) and last >= 0.9 * mid


def simulated_boundary(cfg: dict, mode: str, lo: float, hi: float, step: float = 2.0) -> float:
    """Smallest round-trip delay (ms, on a `step` grid) at which the oscillation persists."""
    duration = 15.0 if mode == "speed" else 45.0
    for d in np.arange(lo, hi + 1e-9, step):
        if oscillation_persists(simulate(cfg, mode, duration=duration, delay_ms=float(d)), mode):
            return float(d)
    return float("nan")


def analyse(cfg: dict, mode: str) -> dict:
    g = cfg["control"]["speed_pid" if mode == "speed" else "position_pid"]
    n = cfg["control"]["d_filter_n"]
    ts_ms = cfg["project"]["sample_time_s"] * 1000.0
    G = plant_frf(cfg, W, mode == "position")
    ideal = margins(pid_frf(g, W, None) * G, W)
    filt = margins(pid_frf(g, W, n) * G, W)
    sampled = filt["tau_ms"] - ts_ms / 2.0
    disc = discrete_margins(cfg, mode)
    lo = max(0.0, 2.0 * np.floor((disc["tau_ms"] - 20.0) / 2.0))
    sim = simulated_boundary(cfg, mode, lo, disc["tau_ms"] + 40.0)
    return {"mode": mode, "gains": g, "d_filter_n": n,
            "ideal_pid": ideal, "with_d_filter": filt,
            "with_sampling_tau_ms": sampled, "discrete_exact": disc,
            "simulated_onset_ms": sim}


def plot_bode(cfg: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 2, figsize=(10, 6), sharex="col")
    for col, mode in enumerate(("speed", "position")):
        g = cfg["control"]["speed_pid" if mode == "speed" else "position_pid"]
        G = plant_frf(cfg, W, mode == "position")
        for n, style, lab in ((None, "--", "ideal PID"), (cfg["control"]["d_filter_n"], "-",
                                                           f"PID, D filter N={cfg['control']['d_filter_n']:g}")):
            L = pid_frf(g, W, n) * G
            m = margins(L, W)
            axes[0, col].semilogx(W, 20 * np.log10(np.abs(L)), style, label=lab)
            axes[1, col].semilogx(W, np.unwrap(np.angle(L)) * 180 / np.pi, style,
                                  label=f"{lab}: PM={m['pm_deg']:.1f}°, wc={m['wc']:.1f} rad/s")
        axes[0, col].axhline(0, color="k", lw=0.6)
        axes[1, col].axhline(-180, color="k", lw=0.6)
        axes[0, col].set_title(f"{mode} loop  (Kp={g['kp']:g}, Ki={g['ki']:g}, Kd={g['kd']:g})")
        axes[0, col].set_ylabel("|L| [dB]"); axes[1, col].set_ylabel("phase [deg]")
        axes[1, col].set_xlabel("ω [rad/s]"); axes[1, col].legend(fontsize=8)
        for a in axes[:, col]:
            a.grid(True, which="both", alpha=0.3)
            a.set_xlim(1e-1, 1e3)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)


def main() -> None:
    cfg = load_config(overrides=sys.argv[1:])
    results = {mode: analyse(cfg, mode) for mode in ("speed", "position")}
    for mode, r in results.items():
        print(f"\n{mode.upper()} loop  gains={r['gains']}")
        print(f"  ideal PID      : wc={r['ideal_pid']['wc']:.2f} rad/s  PM={r['ideal_pid']['pm_deg']:.1f} deg"
              f"  tau_max={r['ideal_pid']['tau_ms']:.1f} ms")
        print(f"  + D filter N={r['d_filter_n']:g}: wc={r['with_d_filter']['wc']:.2f} rad/s"
              f"  PM={r['with_d_filter']['pm_deg']:.1f} deg  tau_max={r['with_d_filter']['tau_ms']:.1f} ms")
        print(f"  + ZOH (Ts/2)   : tau_max={r['with_sampling_tau_ms']:.1f} ms")
        print(f"  exact discrete : wc={r['discrete_exact']['wc']:.2f} rad/s  PM={r['discrete_exact']['pm_deg']:.1f} deg"
              f"  tau_max={r['discrete_exact']['tau_ms']:.1f} ms")
        print(f"  local-loop sim : oscillation starts at {r['simulated_onset_ms']:.0f} ms round trip")
    out = ROOT / "analysis" / "results" / "delay_margin.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    plot_bode(cfg, ROOT / "docs" / "report" / "figures" / "fig_bode_margin.png")
    print(f"\nsaved {out.relative_to(ROOT)} and docs/report/figures/fig_bode_margin.png")


if __name__ == "__main__":
    main()
