# Remote DC Motor Speed & Position Control Digital Twin

ENME506 Project 6.2 — German International University

A software digital twin of a remotely controlled DC motor. The **plant** (motor model,
1 ms steps, real time) and the **controller** (discrete PID, 10 ms) are two separate
programs that talk over **TCP or UDP**. An impairment layer adds delay, jitter and packet
loss so we can measure how the network limits the control loop. A UI shows the twin live.

## Repository structure

```text
plant/          motor_model.py (P1), validate_model.py, plant_server.py
controller/     pid.py, local_loop.py, controller_client.py, delay_margin.py (P2)
net/            protocol.py, tcp_link.py, udp_link.py, impairment.py
ui/             live digital-twin dashboard (P5)
experiments/    run_matrix.py (experiment runner) and data/ (all experiment logs)
analysis/       metrics.py, make_figures.py, results/ (summary.csv, delay margins)
common/         config.py (config.yaml loader), logger.py (CSV logs)
tools/          fake_plant.py, send_ui_config.py, telemetry_monitor.py
tests/          pytest suite (unit + localhost integration tests)
docs/           report sections, figures, demo script, two-laptop test
matlab/         MATLAB reference model and MS1 delay-margin check
config.yaml     the ONE place for ports, rates, gains and impairments
```

## Setup

Python 3.11+ (tested with 3.13).

```bash
git clone https://github.com/karimelzarea/remote-dc-motor-digital-twin.git
cd remote-dc-motor-digital-twin
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest -q                  # 38 tests, about 1 min (UI tests need Tkinter + a display)
```

## Run it

Three terminals, same laptop:

```bash
python plant/plant_server.py                       # terminal 1: plant (TCP 5000 + UDP 5001)
python controller/controller_client.py             # terminal 2: controller, Ctrl+C to stop
python ui/twin_ui.py                               # terminal 3: live UI (needs Tkinter)
```

Switch transport with **one line** in `config.yaml` (`network.protocol: "udp"`) or with
`--protocol udp`. Any setting can be overridden: `--set impairments.delay_ms=40`.

Change things **while it runs** (this is what the UI's sliders send):

```bash
python tools/send_ui_config.py --delay-ms 80       # then change the setpoint -> oscillation
python tools/send_ui_config.py --setpoint 0.3
python tools/send_ui_config.py --loss 10 --protocol udp
python tools/telemetry_monitor.py                  # check the UI feed without the UI
```

Two laptops: see [docs/two_laptop_test.md](docs/two_laptop_test.md).

## Reproduce every result

```bash
python plant/validate_model.py          # model vs MATLAB (< 1 % error)
python controller/delay_margin.py       # predicted delay margins + Bode figure
python experiments/run_matrix.py        # E1–E7, 2 repeats, ~20 min, real sockets
python analysis/make_figures.py         # all figures + docs/report/results_tables.md
python docs/build_report.py             # join the sections into docs/report/FULL_REPORT.md
```

`python experiments/run_matrix.py --dry-run` does one short run per experiment (~20 s).

## Shared interface

Newline-delimited JSON over TCP, one JSON object per UDP datagram (`net/protocol.py`).

```json
{"type":"cmd","seq":n,"t_send":t,"u":volts,"mode":"speed"}
{"type":"state","seq":n,"t_send":t,"omega":w,"theta":th,"i":i,"ack":m}
{"type":"ui_telemetry","seq":n,"t_send":t,"r":..,"omega":..,"theta":..,"u":..,"error":..,
 "rtt_ms":..,"sent":..,"received":..,"lost":..,"mode":..,"protocol":..}
{"type":"ui_config","seq":n,"mode":..,"protocol":..,"setpoint":..,"delay_ms":..,"jitter_ms":..,"loss_percent":..}
```

Command `seq` starts at 1, so `ack: 0` means "no command received yet". Ports: plant TCP
5000, plant UDP 5001, UI telemetry 5002 (controller → UI), UI config 5003 (UI → controller).

## Key numbers

| | value |
|---|---|
| Speed PID (Kp, Ki, Kd), D filter | 100, 200, 10, N = 200 rad/s |
| Position PID (Kp, Ki, Kd) | 60, 2, 20 (retuned in MS4) |
| Predicted delay margin, speed loop | 86.8 ms continuous → **67.9 ms** for the real sampled controller |
| Predicted delay margin, position loop | 227.8 ms |
| Delay-robust speed gains (E6) | 40, 100, 2 → 185 ms margin |

See `docs/report/` for the analysis and `docs/report/results_tables.md` for all measurements.

## Team

| Member | Owns | Backs up |
|---|---|---|
| P1 | Plant and modelling | P2 |
| P2 | PID control | P1 |
| P3 | TCP transport | P4 |
| P4 | UDP and impairments | P3 |
| P5 | Digital-twin UI | P6 |
| P6 | Integration, QA, and submission | P5 |

`net/protocol.py`, `net/tcp_link.py`, `net/udp_link.py`, `net/impairment.py` and
`plant/plant_server.py` were written by P6 as working reference versions so integration
and experiments could start without waiting. Their owners (P3, P4, P1) may replace them,
**keeping the same function names and message fields** so the rest still runs, and the
tests in `tests/` must still pass.

## Milestones (recovery plan, 10–17 Dec)

| Milestone | Deadline | Status |
|---|---|---|
| MS1 Kick-off and setup | done | ✅ |
| MS2 Local loop + standalone TCP/UDP links | Fri 11 Dec | ✅ |
| MS3 Networked loop over TCP and UDP | Sun 13 Dec | ✅ (two-laptop test still to do in person) |
| MS4 Impairments + final UI + experiment runner | Mon 14 Dec (code freeze) | ✅ |
| MS5 Experiments + section drafts | Tue 15 Dec | ✅ data, figures, all section drafts |
| MS6 Report, rehearsal, submission | Wed 16 Dec | report merged; section owners to review, two-laptop test and submission pending |
