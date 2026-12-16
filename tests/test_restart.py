"""Restarting either program must never leave the motor dead (demo robustness)."""
import subprocess
import sys
import time

import pytest

from common.config import ROOT, load_config
from controller.controller_client import Controller
from net import protocol

PORTS = ["network.tcp_port=5200", "network.udp_port=5201", "network.ui_port=5202",
         "network.ui_config_port=5203"]


def start_plant():
    sets = [x for p in PORTS for x in ("--set", p)]
    p = subprocess.Popen([sys.executable, str(ROOT / "plant" / "plant_server.py"), *sets],
                         cwd=ROOT, stdout=subprocess.PIPE, text=True)
    assert "listening" in p.stdout.readline()
    return p


def stop(p):
    p.terminate()
    p.wait()
    p.stdout.close()


def make_controller(proto):
    return Controller(load_config(overrides=PORTS + [f"network.protocol={proto}"]), verbose=False)


def drive(ctrl, seconds):
    """Run the control loop in real time with the setpoint already applied; return the rows."""
    rows, t0 = [], time.perf_counter()
    for k in range(int(seconds * 100)):
        rows.append(ctrl.step(1.0 + k * 0.01))
        time.sleep(max(0.0, t0 + (k + 1) * 0.01 - time.perf_counter()))
    return rows


@pytest.fixture
def plant():
    procs = [start_plant()]

    def restart():
        stop(procs[-1])
        procs.append(start_plant())
    yield restart
    if procs[-1].poll() is None:
        stop(procs[-1])


@pytest.mark.parametrize("proto", ["tcp", "udp"])
@pytest.mark.parametrize("first_seq_lost", [False, True])
def test_new_controller_gets_the_motor_back(plant, proto, first_seq_lost):
    old = make_controller(proto)
    drive(old, 3.0)
    old.close()
    if first_seq_lost:
        time.sleep(0.7)                  # past the watchdog, so only the lost seq 1 matters
    new = make_controller(proto)
    if first_seq_lost:
        new.cmd_seq = 1                  # the plant sees seq 2 first, as after a dropped packet
    rows = drive(new, 1.5)
    new.close()
    assert rows[-1]["omega"] > 0.4 and not rows[-1]["watchdog"]
    assert rows[-1]["rtt_ms"] == rows[-1]["rtt_ms"]          # RTT is measured again (not NaN)


@pytest.mark.parametrize("proto", ["tcp", "udp"])
def test_controller_survives_a_plant_restart(plant, proto):
    ctrl = make_controller(proto)
    drive(ctrl, 3.0)
    plant()                              # plant process killed and started again
    rows = drive(ctrl, 2.0)
    ctrl.close()
    assert rows[-1]["omega"] > 0.4 and not rows[-1]["watchdog"]


def test_switch_to_unreachable_tcp_does_not_stop_the_loop():
    ctrl = make_controller("udp")        # no plant is running at all
    t0 = time.perf_counter()
    ctrl._switch_protocol("tcp")
    ctrl.step(0.0)
    assert time.perf_counter() - t0 < 0.3
    assert ctrl.protocol == "tcp"
    ctrl.close()


def test_packet_counters_continue_after_a_protocol_switch(plant):
    ctrl = make_controller("udp")
    before = drive(ctrl, 1.0)[-1]["received"]
    ctrl._switch_protocol("tcp")
    after = drive(ctrl, 1.0)[-1]
    ctrl.close()
    assert after["received"] > before + 80
    assert after["lost"] < 20
