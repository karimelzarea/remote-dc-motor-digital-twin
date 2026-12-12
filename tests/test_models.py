import numpy as np

from common.config import ROOT, load_config
from controller.delay_margin import discrete_margins
from controller.local_loop import simulate
from analysis.metrics import step_metrics
from plant.motor_model import MotorModel


def test_motor_matches_matlab_reference():
    ref = np.loadtxt(ROOT / "matlab" / "matlab_ref_speed_step.csv", delimiter=",")
    m, w = MotorModel(), [0.0]
    for _ in range(len(ref) - 1):
        m.step_rk4(1.0, 0.001)
        w.append(m.omega)
    assert np.max(np.abs(np.array(w) - ref[:, 1])) / ref[-1, 1] < 0.01


def test_local_speed_loop_tracks_step():
    res = simulate(load_config(), "speed", duration=5.0)
    m = step_metrics(res["t"], res["omega"], res["u"], res["r"])
    assert m["status"] == "stable" and abs(m["ss_error"]) < 1e-3 and m["overshoot_pct"] < 5


def test_local_position_loop_tracks_step():
    res = simulate(load_config(), "position", duration=6.0)
    m = step_metrics(res["t"], res["theta"], res["u"], res["r"])
    assert m["status"] == "stable" and m["overshoot_pct"] < 2


def test_delay_margin_prediction_matches_simulation():
    cfg = load_config()
    tau = discrete_margins(cfg, "speed")["tau_ms"]
    below = simulate(cfg, "speed", duration=6.0, delay_ms=tau - 10)
    above = simulate(cfg, "speed", duration=6.0, delay_ms=tau + 10)
    assert step_metrics(below["t"], below["omega"], below["u"], below["r"])["status"] == "stable"
    assert step_metrics(above["t"], above["omega"], above["u"], above["r"])["status"] == "oscillating"
