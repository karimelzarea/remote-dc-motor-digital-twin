"""Experiment runner (owner: P6, MS4).

Runs every experiment as two real programs talking over the network, exactly like the
demo: a fresh plant_server.py and a controller_client.py per run. Each run is logged to
experiments/data/<E>/<run>_rep<k>.csv and summarised in analysis/results/summary.csv.

  E1 baseline         TCP, UDP at 0 ms                                  (Must)
  E2 delay sweep      0, 20, 40, 60, 80, 100 ms round trip  x TCP, UDP  (Must)
  E3 jitter           40 ms + jitter 0, 5, 10, 20 ms        x TCP, UDP  (Should)
  E4 packet loss      0, 5, 10, 20 %                        x TCP, UDP  (Must)
  E5 position mode    0, 100, 200, 250 ms                   x TCP, UDP  (Should)
  E6 robust gains     default vs delay-robust speed gains, 0-150 ms, UDP (Could)
  E7 fine sweep       46-64 ms around the predicted delay margin, 10 s, TCP, UDP

    python experiments/run_matrix.py                 # everything, 2 repeats
    python experiments/run_matrix.py --only E2,E4
    python experiments/run_matrix.py --dry-run       # one short run per experiment
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analysis.metrics import run_metrics

PY = sys.executable
DATA = ROOT / "experiments" / "data"
SUMMARY = ROOT / "analysis" / "results" / "summary.csv"

ROBUST_GAINS = "40,100,2"      # E6: delay margin 185 ms (see docs/report/03_control.md)


def build_matrix() -> dict[str, list[dict]]:
    """Each run: name, controller CLI args, duration."""
    m: dict[str, list[dict]] = {}
    m["E1"] = [{"name": f"{p}_baseline", "args": ["--protocol", p, "--delay-ms", "0"]}
               for p in ("tcp", "udp")]
    m["E2"] = [{"name": f"{p}_delay{d:03d}", "args": ["--protocol", p, "--delay-ms", str(d)]}
               for p in ("tcp", "udp") for d in (0, 20, 40, 60, 80, 100)]
    m["E3"] = [{"name": f"{p}_jitter{j:02d}",
                "args": ["--protocol", p, "--delay-ms", "40", "--jitter-ms", str(j)]}
               for p in ("tcp", "udp") for j in (0, 5, 10, 20)]
    m["E4"] = [{"name": f"{p}_loss{l:02d}", "args": ["--protocol", p, "--loss", str(l)]}
               for p in ("tcp", "udp") for l in (0, 5, 10, 20)]
    m["E5"] = [{"name": f"{p}_pos_delay{d:03d}",
                "args": ["--protocol", p, "--mode", "position", "--delay-ms", str(d)], "duration": 10.0}
               for p in ("tcp", "udp") for d in (0, 100, 200, 250)]
    m["E6"] = [{"name": f"udp_{g}_delay{d:03d}",
                "args": ["--protocol", "udp", "--delay-ms", str(d)] + (["--gains", ROBUST_GAINS] if g == "robust" else [])}
               for g in ("default", "robust") for d in (0, 60, 80, 100, 150)]
    m["E7"] = [{"name": f"{p}_fine{d:03d}",
                "args": ["--protocol", p, "--delay-ms", str(d)], "duration": 10.0}
               for p in ("tcp", "udp") for d in (46, 50, 54, 56, 58, 60, 62, 64)]
    return m


def wait_for_line(proc: subprocess.Popen, text: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if text in line:
            return
        if proc.poll() is not None:
            raise RuntimeError("plant exited early:\n" + line + proc.stdout.read())
    raise TimeoutError("plant did not start")


def run_one(args: list[str], duration: float, log: Path, extra_set: list[str]) -> None:
    sets = [x for s in extra_set for x in ("--set", s)]
    plant = subprocess.Popen([PY, str(ROOT / "plant" / "plant_server.py"), *sets],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT)
    try:
        wait_for_line(plant, "listening")
        log.parent.mkdir(parents=True, exist_ok=True)
        res = subprocess.run([PY, str(ROOT / "controller" / "controller_client.py"), *args, *sets,
                              "--duration", str(duration), "--log", str(log), "--quiet"],
                             cwd=ROOT, capture_output=True, text=True, timeout=duration + 30)
        if res.returncode != 0:
            raise RuntimeError(f"controller failed:\n{res.stdout}\n{res.stderr}")
    finally:
        plant.terminate()
        try:
            plant.wait(timeout=5)
        except subprocess.TimeoutExpired:
            plant.kill()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="comma-separated experiment ids, e.g. E1,E2")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--duration", type=float, default=6.0, help="seconds per speed run")
    ap.add_argument("--dry-run", action="store_true", help="first run of each experiment, once, 3 s")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="config override passed to plant and controller")
    args = ap.parse_args()

    matrix = build_matrix()
    ids = args.only.split(",") if args.only else list(matrix)
    jobs = []
    for eid in ids:
        runs = matrix[eid][:1] if args.dry_run else matrix[eid]
        for run in runs:
            for rep in range(1 if args.dry_run else args.repeats):
                jobs.append((eid, run, rep + 1))

    rows, t_start = [], time.monotonic()
    for i, (eid, run, rep) in enumerate(jobs, 1):
        duration = 3.0 if args.dry_run else run.get("duration", args.duration)
        folder = DATA / ("dry_run" if args.dry_run else eid)
        log = folder / f"{run['name']}_rep{rep}.csv"
        print(f"[{i:3d}/{len(jobs)}] {eid} {run['name']} rep {rep} ...", end=" ", flush=True)
        run_one(run["args"], duration, log, args.set)
        m = run_metrics(log)
        print(f"{m['status']:11s} overshoot {m['overshoot_pct']:6.1f} %  settle {m['settling_s']:.2f} s  "
              f"rtt {m['rtt_mean_ms']:.1f} ms  lost {m['lost']}")
        rows.append({"experiment": eid, "run": run["name"], "repeat": rep,
                     "args": " ".join(run["args"]), "log": str(log.relative_to(ROOT)), **m})

    if not args.dry_run and rows:
        SUMMARY.parent.mkdir(parents=True, exist_ok=True)
        old = []
        if SUMMARY.exists():                        # keep results of experiments not re-run
            with open(SUMMARY, newline="") as f:
                old = [r for r in csv.DictReader(f) if r["experiment"] not in ids]
        with open(SUMMARY, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(old + rows)
        print(f"summary: {SUMMARY.relative_to(ROOT)}")
    print(f"done: {len(jobs)} runs in {time.monotonic() - t_start:.0f} s")


if __name__ == "__main__":
    main()
