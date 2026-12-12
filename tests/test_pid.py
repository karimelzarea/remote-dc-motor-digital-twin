from controller.pid import PID


def test_saturation_limits_output():
    pid = PID(100, 0, 0, ts=0.01, u_max=12)
    assert pid.update(1.0, 0.0) == 12.0
    assert pid.update(-1.0, 0.0) == -12.0


def test_anti_windup_stops_integrator_when_saturated():
    pid = PID(100, 200, 0, ts=0.01, u_max=12)
    for _ in range(500):
        pid.update(1.0, 0.0)          # saturated the whole time
    assert pid.integral < 1e-9          # did not wind up
    u = pid.update(1.0, 0.95)           # small error after the transient
    assert u < 12.0                     # comes out of saturation at once


def test_no_derivative_kick_on_setpoint_step():
    pid = PID(0, 0, 10, ts=0.01, u_max=1e9)
    pid.update(0.0, 0.0)
    assert pid.update(1.0, 0.0) == 0.0  # D acts on y only


def test_integrator_freeze():
    pid = PID(0, 100, 0, ts=0.01, u_max=1e9)
    pid.update(1.0, 0.0)
    i = pid.integral
    pid.update(1.0, 0.0, freeze_integrator=True)
    assert pid.integral == i
