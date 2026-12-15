"""Run every remaining experiment automatically (ENME506 Project 6.2).

Run from the repo folder:
    python run_experiments.py            # everything (about 12 minutes)
    python run_experiments.py E2 E4      # only some experiments

For each run it starts a fresh plant (this avoids the plant getting stuck
between runs), runs the controller for a fixed time, saves the CSV in
logs/experiments/, and stops the plant. Each run's summary line is also
written to logs/experiments/summary.txt.

Experiments (from the recovery plan, 2 repeats each):
  E1  baseline, no impairment, TCP and UDP
  E2  delay sweep 0/20/40/60/80/100 ms, TCP and UDP
  E3  jitter 0/10/20 ms on top of 40 ms delay, UDP
  E4  packet loss 0/5/10/20 %, TCP and UDP
  E5  position mode (setpoint 1 rad), 0 and 40 ms delay, UDP
"""
import subprocess
import sys
import time
from pathlib import Path

PY = sys.executable
OUT = Path("logs") / "experiments"
REPEATS = 2
DURATION = 6          # seconds per run (speed runs)

# (name, controller arguments, duration)
RUNS = []
for proto in ("tcp", "udp"):
    RUNS.append((f"E1_{proto}", ["--protocol", proto], DURATION))
for proto in ("tcp", "udp"):
    for d in (0, 20, 40, 60, 80, 100):
        RUNS.append((f"E2_{proto}_delay{d}", ["--protocol", proto, "--delay-ms", str(d)], DURATION))
for j in (0, 10, 20):
    RUNS.append((f"E3_udp_delay40_jitter{j}",
                 ["--protocol", "udp", "--delay-ms", "40", "--jitter-ms", str(j)], DURATION))
for proto in ("tcp", "udp"):
    for loss in (0, 5, 10, 20):
        RUNS.append((f"E4_{proto}_loss{loss}", ["--protocol", proto, "--loss", str(loss)], DURATION))
for d in (0, 40):
    RUNS.append((f"E5_udp_position_delay{d}",
                 ["--protocol", "udp", "--mode", "position", "--delay-ms", str(d)], 8))


def start_plant():
    plant = subprocess.Popen([PY, "-m", "plant.plant_server"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)                       # give it time to open its ports
    if plant.poll() is not None:
        raise RuntimeError("plant did not start - is another plant still running? Close it first.")
    return plant


def stop_plant(plant):
    plant.terminate()
    try:
        plant.wait(timeout=5)
    except subprocess.TimeoutExpired:
        plant.kill()
    time.sleep(1.0)                       # let Windows free the ports


def main():
    wanted = [a.upper() for a in sys.argv[1:]]
    runs = [r for r in RUNS if not wanted or r[0].split("_")[0] in wanted]
    OUT.mkdir(parents=True, exist_ok=True)
    summary_file = OUT / "summary.txt"
    total = len(runs) * REPEATS
    n = 0
    print(f"{total} runs, about {total * (DURATION + 4) // 60 + 1} minutes. Don't touch the plant/controller ports meanwhile.")
    with open(summary_file, "a", encoding="utf-8") as summary:
        for name, args, dur in runs:
            for rep in range(1, REPEATS + 1):
                n += 1
                log = OUT / f"{name}_r{rep}.csv"
                print(f"[{n}/{total}] {log.name} ...", end=" ", flush=True)
                plant = start_plant()
                try:
                    res = subprocess.run([PY, "-m", "controller.controller_client", *args,
                                          "--duration", str(dur), "--log", str(log)],
                                         capture_output=True, text=True, timeout=dur + 60)
                finally:
                    stop_plant(plant)
                line = next((l for l in res.stdout.splitlines() if "rise_s=" in l), "")
                if not line:
                    line = "NO SUMMARY - " + (res.stderr.strip().splitlines() or ["?"])[-1]
                ok = "received=0" not in line and not line.startswith("NO SUMMARY")
                print("ok" if ok else "PROBLEM")
                summary.write(f"{log.name}: {line.replace('[controller] ', '')}\n")
                summary.flush()
    print(f"\nDone. CSVs and summary.txt are in {OUT}/")


if __name__ == "__main__":
    main()
