"""Make every report figure and table from the experiment logs (owner: P6, MS5).

Reads analysis/results/summary.csv (written by experiments/run_matrix.py) and the logs in
experiments/data/, and writes
  docs/report/figures/fig_*.png
  docs/report/results_tables.md
  analysis/results/predicted_vs_measured.csv

    python analysis/make_figures.py
"""
from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from analysis.metrics import load_run_csv, step_metrics
from common.config import load_config
from controller.local_loop import make_motor, simulate

FIG = ROOT / "docs" / "report" / "figures"
RES = ROOT / "analysis" / "results"
COL = {"tcp": "#1f6fb2", "udp": "#d9711c", "local": "#444444", "default": "#d9711c", "robust": "#2a9d55"}
plt.rcParams.update({"figure.dpi": 110, "axes.grid": True, "grid.alpha": 0.3, "font.size": 9})


def load_summary() -> list[dict]:
    with open(RES / "summary.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = float(v)
            except (TypeError, ValueError):
                pass
    return rows


def param(run: str, key: str) -> float:
    """'udp_delay080' -> 80 for key 'delay'."""
    part = run.split(key)[-1]
    digits = "".join(ch for ch in part if ch.isdigit())
    return float(digits)


def group(rows, eid, key, filt=lambda r: True):
    """{protocol_or_variant: {x: [rows]}}"""
    out = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r["experiment"] == eid and filt(r):
            variant = r["run"].split("_")[1] if eid == "E6" else r["run"].split("_")[0]
            out[variant][param(r["run"], key)].append(r)
    return out


def mean(rs, k):
    v = [r[k] for r in rs if isinstance(r[k], float) and r[k] == r[k]]
    return float(np.mean(v)) if v else float("nan")


def log_of(rows, eid, run, rep=1.0):
    for r in rows:
        if r["experiment"] == eid and r["run"] == run and r["repeat"] == rep:
            return load_run_csv(ROOT / r["log"])
    return None


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=150)
    plt.close(fig)


# ---------------------------------------------------------------------------------------
def fig_open_loop(cfg):
    """P1: response of the motor alone to 1 V (no controller)."""
    h = cfg["project"]["plant_step_s"]
    motor, x = make_motor(cfg), [(0.0, 0.0)]
    for _ in range(3000):
        motor.step_rk4(1.0, h)
        x.append((motor.omega, motor.theta))
    x = np.array(x)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4))
    for ax, y, lab, title in zip(axes, x.T, ("ω [rad/s]", "θ [rad]"), ("Speed", "Position")):
        ax.plot(np.arange(len(y)) * h, y, color=COL["tcp"])
        ax.set_xlabel("t [s]"); ax.set_ylabel(lab); ax.set_title(f"{title}, 1 V step, open loop")
    save(fig, "fig_open_loop.png")


def fig_e1(rows, cfg):
    local = simulate(cfg, "speed", duration=6.0)
    fig, (a1, a2) = plt.subplots(2, 1, sharex=True, figsize=(7, 5))
    a1.plot(local["t"], local["r"], "k:", lw=1, label="setpoint")
    a1.plot(local["t"], local["omega"], color=COL["local"], lw=2.5, alpha=0.4, label="local loop (no network)")
    a2.plot(local["t"], local["u"], color=COL["local"], lw=2.5, alpha=0.4)
    for p in ("tcp", "udp"):
        d = log_of(rows, "E1", f"{p}_baseline")
        if d is None:
            continue
        a1.plot(d["t"], d["omega"], color=COL[p], lw=1, label=f"{p.upper()} (networked)")
        a2.plot(d["t"], d["u"], color=COL[p], lw=1)
    a1.set_ylabel("ω [rad/s]"); a1.legend(); a2.set_ylabel("u [V]"); a2.set_xlabel("t [s]")
    a1.set_title("E1 baseline: networked loop vs local loop, 0 ms added delay")
    save(fig, "fig_e1_baseline.png")


def fig_e2(rows, cfg, predicted_tau):
    g = group(rows, "E2", "delay")
    delays = sorted({x for v in g.values() for x in v})
    fig, axes = plt.subplots(2, 1, sharex=True, figsize=(7, 6))
    cmap = plt.get_cmap("viridis")
    for ax, p in zip(axes, ("tcp", "udp")):
        for i, dly in enumerate(delays):
            d = log_of(rows, "E2", f"{p}_delay{int(dly):03d}")
            if d is not None:
                ax.plot(d["t"], d["omega"], color=cmap(i / max(1, len(delays) - 1)), lw=1, label=f"{dly:g} ms")
        ax.set_ylabel("ω [rad/s]"); ax.set_title(f"E2 {p.upper()}: speed step vs added round-trip delay")
    axes[0].legend(ncol=3, fontsize=8); axes[1].set_xlabel("t [s]")
    save(fig, "fig_e2_delay_traces.png")

    # summary vs delay, with prediction
    fine = np.arange(0, 102, 2)
    pred = []
    for dly in fine:
        r = simulate(cfg, "speed", duration=6.0, delay_ms=float(dly))
        pred.append(step_metrics(r["t"], r["omega"], r["u"], r["r"]))
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.8))
    a1.plot(fine, [m["overshoot_pct"] for m in pred], color=COL["local"], lw=2, alpha=0.5, label="local-loop prediction")
    a2.plot(fine, [m["u_tail_pp_v"] for m in pred], color=COL["local"], lw=2, alpha=0.5, label="local-loop prediction")
    for p in ("tcp", "udp"):
        xs = sorted(g[p])
        for ax, k in ((a1, "overshoot_pct"), (a2, "u_tail_pp_v")):
            ys = [[r[k] for r in g[p][x]] for x in xs]
            ax.plot(xs, [np.mean(y) for y in ys], "o-", color=COL[p], label=f"{p.upper()} measured (mean of repeats)")
            for x, y in zip(xs, ys):
                ax.plot([x] * len(y), y, ".", color=COL[p], alpha=0.5)
    for ax in (a1, a2):
        ax.axvline(predicted_tau, color="r", ls="--", lw=1)
        ax.text(predicted_tau + 1, ax.get_ylim()[1] * 0.9, f"predicted\nmargin {predicted_tau:.0f} ms", color="r", fontsize=8)
        ax.set_xlabel("added round-trip delay [ms]")
    a1.set_ylabel("overshoot [%]"); a1.set_title("Overshoot vs delay")
    a2.set_ylabel("u peak-to-peak, last 1.5 s [V]"); a2.set_title("Sustained oscillation vs delay")
    a2.axhline(2.0, color="k", lw=0.6, ls=":")
    a1.legend(fontsize=8)
    save(fig, "fig_e2_delay_summary.png")

    out = []
    for dly in delays:
        i = int(np.argmin(np.abs(fine - dly)))
        row = {"delay_ms": dly, "pred_overshoot_pct": pred[i]["overshoot_pct"], "pred_status": pred[i]["status"]}
        for p in ("tcp", "udp"):
            rs = g[p].get(dly, [])
            row[f"{p}_overshoot_pct"] = mean(rs, "overshoot_pct")
            row[f"{p}_u_tail_pp_v"] = mean(rs, "u_tail_pp_v")
            row[f"{p}_status"] = "/".join(sorted({r["status"] for r in rs}))
            row[f"{p}_rtt_mean_ms"] = mean(rs, "rtt_mean_ms")
        out.append(row)
    RES.mkdir(parents=True, exist_ok=True)
    with open(RES / "predicted_vs_measured.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader(); w.writerows(out)
    return out


def fig_e3(rows):
    g = group(rows, "E3", "jitter")
    fig, (a1, a2, a3) = plt.subplots(1, 3, figsize=(11, 3.6))
    for p in ("tcp", "udp"):
        xs = sorted(g[p])
        a1.plot(xs, [mean(g[p][x], "overshoot_pct") for x in xs], "o-", color=COL[p], label=p.upper())
        a2.plot(xs, [mean(g[p][x], "rtt_p95_ms") for x in xs], "o-", color=COL[p], label=p.upper())
        a3.plot(xs, [mean(g[p][x], "ripple_pct") for x in xs], "o-", color=COL[p], label=p.upper())
    a1.set_ylabel("overshoot [%]"); a2.set_ylabel("RTT p95 [ms]"); a3.set_ylabel("ripple, last 1.5 s [% of r]")
    for a in (a1, a2, a3):
        a.set_xlabel("jitter ± [ms] (on top of 40 ms)"); a.legend()
    fig.suptitle("E3 jitter (40 ms round-trip base delay)")
    save(fig, "fig_e3_jitter.png")


def fig_e4(rows):
    g = group(rows, "E4", "loss")
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.6))
    for p in ("tcp", "udp"):
        xs = sorted(g[p])
        axes[0].plot(xs, [mean(g[p][x], "iae") for x in xs], "o-", color=COL[p], label=p.upper())
        axes[1].plot(xs, [mean(g[p][x], "rtt_p95_ms") for x in xs], "o-", color=COL[p], label=p.upper())
        axes[2].plot(xs, [mean(g[p][x], "stale_pct") for x in xs], "o-", color=COL[p], label=p.upper())
    axes[0].set_ylabel("IAE"); axes[1].set_ylabel("RTT p95 [ms]"); axes[2].set_ylabel("ticks with stale data [%]")
    for a in axes:
        a.set_xlabel("packet loss [%]"); a.legend()
    fig.suptitle("E4 packet loss (0 ms added delay)")
    save(fig, "fig_e4_loss_summary.png")

    fig, (a1, a2) = plt.subplots(2, 1, sharex=True, figsize=(7, 5))
    for p in ("tcp", "udp"):
        d = log_of(rows, "E4", f"{p}_loss20")
        if d is None:
            continue
        a1.plot(d["t"], d["omega"], color=COL[p], lw=1, label=f"{p.upper()}, 20 % loss")
        a2.plot(d["t"], d["state_age_ms"], color=COL[p], lw=0.8, label=p.upper())
    d0 = log_of(rows, "E4", "udp_loss00")
    if d0 is not None:
        a1.plot(d0["t"], d0["omega"], "k:", lw=1, label="0 % loss")
    a1.set_ylabel("ω [rad/s]"); a1.legend(fontsize=8)
    a2.set_ylabel("age of newest state [ms]"); a2.set_xlabel("t [s]"); a2.legend(fontsize=8)
    a2.axhline(50, color="r", ls="--", lw=0.8); a2.text(0.05, 55, "stale limit 50 ms", color="r", fontsize=8)
    a1.set_title("E4: 20 % loss. UDP drops samples; TCP stalls (head-of-line blocking)")
    save(fig, "fig_e4_loss_traces.png")


def fig_e5(rows):
    g = group(rows, "E5", "delay")
    fig, axes = plt.subplots(2, 1, sharex=True, figsize=(7, 5.5))
    for ax, p in zip(axes, ("tcp", "udp")):
        for dly in sorted(g[p]):
            d = log_of(rows, "E5", f"{p}_pos_delay{int(dly):03d}")
            if d is not None:
                ax.plot(d["t"], d["theta"], lw=1, label=f"{dly:g} ms")
        ax.plot(d["t"], d["r"], "k:", lw=1)
        ax.set_ylabel("θ [rad]"); ax.set_title(f"E5 {p.upper()}: position step vs delay"); ax.legend(fontsize=8)
    axes[1].set_xlabel("t [s]")
    save(fig, "fig_e5_position.png")


def fig_e6(rows, tau_default, tau_robust):
    g = group(rows, "E6", "delay")
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.8))
    for v in ("default", "robust"):
        xs = sorted(g[v])
        a1.plot(xs, [mean(g[v][x], "overshoot_pct") for x in xs], "o-", color=COL[v], label=v)
        a2.plot(xs, [mean(g[v][x], "u_tail_pp_v") for x in xs], "o-", color=COL[v], label=v)
    for a, k in ((a1, "overshoot [%]"), (a2, "u peak-to-peak, last 1.5 s [V]")):
        a.axvline(tau_default, color=COL["default"], ls="--", lw=0.8)
        a.axvline(tau_robust, color=COL["robust"], ls="--", lw=0.8)
        a.set_xlabel("added round-trip delay [ms]"); a.set_ylabel(k); a.legend()
    a1.set_title("E6: default (100/200/10) vs delay-robust (40/100/2)")
    save(fig, "fig_e6_robust_gains.png")


# ---------------------------------------------------------------------------------------
def tables(rows) -> str:
    def fmt(x, nd=1):
        return "–" if not isinstance(x, float) or x != x else f"{x:.{nd}f}"

    lines = ["# Results tables (generated by analysis/make_figures.py)", "",
             "Mean over repeats. Status = `stable` or `oscillating` (sustained oscillation = "
             "unstable in the linear sense; u is limited to ±12 V so it does not blow up). "
             "Settling time: 2 % band, after the step at t = 0.5 s.", ""]
    for eid, title in (("E1", "E1 baseline"), ("E2", "E2 delay sweep"), ("E3", "E3 jitter (40 ms base)"),
                       ("E4", "E4 packet loss"), ("E5", "E5 position mode"), ("E6", "E6 default vs robust gains"),
                       ("E7", "E7 fine delay sweep around the margin (10 s runs)")):
        runs = defaultdict(list)
        for r in rows:
            if r["experiment"] == eid:
                runs[r["run"]].append(r)
        if not runs:
            continue
        lines += [f"## {title}", "",
                  "| run | n | status | overshoot % | settling s | rise s | IAE | u p-p end V | RTT mean ms | RTT p95 ms | lost | stale % |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for name, rs in runs.items():
            status = "/".join(sorted({r["status"] for r in rs}))
            lines.append(f"| {name} | {len(rs)} | {status} | {fmt(mean(rs, 'overshoot_pct'))} | "
                         f"{fmt(mean(rs, 'settling_s'), 2)} | {fmt(mean(rs, 'rise_s'), 2)} | {fmt(mean(rs, 'iae'), 3)} | "
                         f"{fmt(mean(rs, 'u_tail_pp_v'), 2)} | {fmt(mean(rs, 'rtt_mean_ms'))} | "
                         f"{fmt(mean(rs, 'rtt_p95_ms'))} | {fmt(mean(rs, 'lost'), 0)} | {fmt(mean(rs, 'stale_pct'))} |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    cfg = load_config()
    rows = load_summary()
    dm = json.loads((RES / "delay_margin.json").read_text())
    tau = dm["speed"]["discrete_exact"]["tau_ms"]
    from common.config import with_overrides
    from controller.delay_margin import discrete_margins
    tau_robust = discrete_margins(with_overrides(cfg, **{"control.speed_pid": {"kp": 40.0, "ki": 100.0, "kd": 2.0}}),
                                  "speed")["tau_ms"]
    fig_open_loop(cfg)
    present = {r["experiment"] for r in rows}
    if "E1" in present: fig_e1(rows, cfg)
    if "E2" in present: fig_e2(rows, cfg, tau)
    if "E3" in present: fig_e3(rows)
    if "E4" in present: fig_e4(rows)
    if "E5" in present: fig_e5(rows)
    if "E6" in present: fig_e6(rows, tau, tau_robust)
    (ROOT / "docs" / "report" / "results_tables.md").write_text(tables(rows), encoding="utf-8")
    print("figures ->", FIG.relative_to(ROOT), "| tables -> docs/report/results_tables.md")


if __name__ == "__main__":
    main()
