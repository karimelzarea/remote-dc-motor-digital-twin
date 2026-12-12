"""Step-response and network metrics (owner: P6).

Used by the local loop, the experiment runner and the figure script, so every number
in the report is computed the same way.

Stability rule (because u is limited to +/-12 V, an unstable loop does not blow up: it
settles into a limit cycle where u swings between the rails). A run is called
  * "stable"       if the output settles inside the 2 % band and u is quiet at the end,
  * "oscillating"  otherwise (sustained oscillation = loop unstable in the linear sense).
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

TAIL_S = 1.5             # length of the "end of run" window
U_QUIET_PP_V = 2.0       # peak-to-peak u at the end below this = quiet
BAND = 0.02              # 2 % settling band


def step_metrics(t, y, u, r) -> dict:
    t, y, u, r = (np.asarray(a, dtype=float) for a in (t, y, u, r))
    nz = np.flatnonzero(r != 0)
    if len(nz) == 0:
        raise ValueError("setpoint never steps")
    k0 = nz[0]
    t0, rf = t[k0], r[-1]
    ts, ys, us = t[k0:] - t0, y[k0:], u[k0:]
    ts_step = np.median(np.diff(t)) if len(t) > 1 else 0.01

    # rise time 10 % -> 90 %
    try:
        t10 = ts[np.flatnonzero(ys >= 0.1 * rf)[0]]
        t90 = ts[np.flatnonzero(ys >= 0.9 * rf)[0]]
        rise = float(t90 - t10)
    except IndexError:
        rise = float("nan")

    overshoot = float(max(0.0, (ys.max() - rf) / abs(rf) * 100.0))
    outside = np.flatnonzero(np.abs(ys - rf) > BAND * abs(rf))
    if len(outside) == 0:
        settling = 0.0
    elif outside[-1] == len(ys) - 1:
        settling = float("nan")              # never settled
    else:
        settling = float(ts[outside[-1] + 1])

    tail = t >= t[-1] - TAIL_S
    y_tail, u_tail = y[tail], u[tail]
    ripple_pct = float((y_tail.max() - y_tail.min()) / abs(rf) * 100.0)
    u_pp = float(u_tail.max() - u_tail.min())
    ss_err = float(rf - y_tail.mean())
    iae = float(np.sum(np.abs(r[k0:] - ys)) * ts_step)

    settled = not np.isnan(settling) and settling < (ts[-1] - TAIL_S)
    status = "stable" if (settled and u_pp < U_QUIET_PP_V) else "oscillating"
    return {"rise_s": rise, "overshoot_pct": overshoot, "settling_s": settling,
            "ss_error": ss_err, "iae": iae, "ripple_pct": ripple_pct,
            "u_tail_pp_v": u_pp, "status": status}


def network_metrics(rtt_ms, sent, received, lost, stale=None) -> dict:
    rtt = np.asarray([x for x in rtt_ms if x == x and x > 0], dtype=float)  # drop NaN/0
    out = {
        "rtt_mean_ms": float(rtt.mean()) if len(rtt) else float("nan"),
        "rtt_p95_ms": float(np.percentile(rtt, 95)) if len(rtt) else float("nan"),
        "rtt_max_ms": float(rtt.max()) if len(rtt) else float("nan"),
        "sent": int(sent), "received": int(received), "lost": int(lost),
        "loss_obs_pct": float(lost / max(1, received + lost) * 100.0),
    }
    if stale is not None:
        out["stale_pct"] = float(np.mean(np.asarray(stale, dtype=float)) * 100.0)
    return out


def load_run_csv(path: str | Path) -> dict:
    """Read a controller log into numpy arrays (column name -> array)."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"empty log {path}")
    out = {}
    for key in rows[0]:
        try:
            out[key] = np.array([float(r[key]) for r in rows])
        except ValueError:
            out[key] = np.array([r[key] for r in rows])
    return out


def run_metrics(path: str | Path) -> dict:
    d = load_run_csv(path)
    y = d["omega"] if str(d["mode"][0]) == "speed" else d["theta"]
    m = step_metrics(d["t"], y, d["u"], d["r"])
    m.update(network_metrics(d["rtt_ms"], d["sent"][-1], d["received"][-1], d["lost"][-1],
                             d.get("stale")))
    return m
