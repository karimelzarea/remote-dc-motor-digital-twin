"""Integration tests: real sockets on localhost, alternate ports so a running demo is not disturbed."""
import subprocess
import sys
import time

import numpy as np
import pytest

from analysis.metrics import step_metrics
from common.config import ROOT, load_config
from controller.controller_client import Controller
from controller.local_loop import simulate
from net import protocol
from net.impairment import ImpairedLink
from net.tcp_link import TcpClientLink, TcpServerLink
from net.udp_link import UdpClientLink, UdpServerLink

PORTS = ["network.tcp_port=5100", "network.udp_port=5101", "network.ui_port=5102",
         "network.ui_config_port=5103"]


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.005)
    return False


@pytest.mark.parametrize("proto", ["tcp", "udp"])
def test_links_against_fake_plant(proto):
    fake = subprocess.Popen([sys.executable, str(ROOT / "tools" / "fake_plant.py"), "--duration", "5",
                             *[x for p in PORTS for x in ("--set", p)]], stdout=subprocess.DEVNULL, cwd=ROOT)
    try:
        time.sleep(0.5)
        link = TcpClientLink("127.0.0.1", 5100) if proto == "tcp" else UdpClientLink("127.0.0.1", 5101)
        got = []
        for seq in range(1, 51):
            link.send(protocol.make_cmd(seq, 1.0))
            time.sleep(0.002)
            got += link.poll()
        assert wait_for(lambda: got.extend(link.poll()) or len(got) >= 50)
        assert [m["ack"] for m in got][:50] == list(range(1, 51))
        link.close()
    finally:
        fake.terminate()
        fake.wait()


def test_tcp_skips_bad_lines():
    srv = TcpServerLink("127.0.0.1", 5110)
    cli = TcpClientLink("127.0.0.1", 5110)
    assert wait_for(lambda: srv.connected)
    cli._sock.sendall(b"garbage\n" + protocol.encode(protocol.make_cmd(1, 2.0)) + b"\n{\"type\"")
    assert wait_for(lambda: srv._rx)
    msgs = srv.poll()
    assert len(msgs) == 1 and msgs[0]["u"] == 2.0 and srv.bad_lines == 1
    cli.close(); srv.close()


def _pair(proto, port):
    if proto == "tcp":
        srv = TcpServerLink("127.0.0.1", port); cli = TcpClientLink("127.0.0.1", port)
        wait_for(lambda: srv.connected)
    else:
        srv = UdpServerLink("127.0.0.1", port); cli = UdpClientLink("127.0.0.1", port)
    return srv, cli


def test_impairment_delay_and_udp_loss():
    srv, cli = _pair("udp", 5120)
    link = ImpairedLink(cli, "udp", delay_ms=40, loss_percent=20, seed=3)
    t0 = time.perf_counter()
    for seq in range(1, 501):
        link.send(protocol.make_cmd(seq, 0.0))
    first = []
    assert wait_for(lambda: first.extend(srv.poll()) or len(first) > 0)
    assert 0.015 < time.perf_counter() - t0 < 0.05          # ~20 ms one way
    time.sleep(0.1)
    n = len(first) + len(srv.poll())
    assert 340 < n < 460                                     # ~20 % lost
    link.close(); srv.close()


def test_impairment_tcp_keeps_order_under_jitter_and_loss():
    srv, cli = _pair("tcp", 5130)
    link = ImpairedLink(cli, "tcp", delay_ms=20, jitter_ms=15, loss_percent=10, tcp_rto_ms=50, seed=1)
    for seq in range(1, 201):
        link.send(protocol.make_cmd(seq, 0.0))
        time.sleep(0.001)
    got = []
    assert wait_for(lambda: got.extend(srv.poll()) or len(got) >= 200, timeout=5)
    assert [m["seq"] for m in got] == list(range(1, 201))   # nothing lost, nothing reordered
    link.close(); srv.close()


@pytest.mark.parametrize("proto", ["tcp", "udp"])
def test_networked_loop_matches_local_loop(proto):
    """MS3 'done when': at 0 added delay the networked loop matches the local loop."""
    sets = [x for p in PORTS for x in ("--set", p)]
    plant = subprocess.Popen([sys.executable, str(ROOT / "plant" / "plant_server.py"), "--quiet", *sets], cwd=ROOT)
    try:
        time.sleep(0.6)
        cfg = load_config(overrides=PORTS + [f"network.protocol={proto}"])
        ctrl = Controller(cfg, verbose=False)
        rows = []
        t0 = time.perf_counter()
        for k in range(400):
            rows.append(ctrl.step(k * 0.01))
            time.sleep(max(0.0, t0 + (k + 1) * 0.01 - time.perf_counter()))
        ctrl.close()
    finally:
        plant.terminate(); plant.wait()
    t = np.array([r["t"] for r in rows]); w = np.array([r["omega"] for r in rows])
    u = np.array([r["u"] for r in rows]); r = np.array([r["r"] for r in rows])
    local = simulate(cfg, "speed", duration=4.0)
    rms = np.sqrt(np.mean((w - local["omega"][: len(w)]) ** 2))
    assert rms < 0.03 * cfg["control"]["setpoint"]["speed_rad_s"]
    m = step_metrics(t, w, u, r)
    assert abs(m["ss_error"]) < 0.005
