"""Discrete PID controller (owner: P2).

    u[k] = Kp e[k] + I[k] + D[k]

* Integral: forward Euler, I += Ki Ts e.
* Derivative on the MEASUREMENT (not the error), so a setpoint step gives no
  derivative kick. First-order filter with pole N, discretised with backward Euler:
      D[k] = (D[k-1] - Kd N (y[k] - y[k-1])) / (1 + N Ts)
  Continuous equivalent: Kd s N / (s + N) acting on -y.
* Saturation at +/- u_max.
* Anti-windup by conditional integration: the integrator only runs when the output is
  not saturated, or when the error would drive it back out of saturation.
* freeze_integrator=True holds I constant (used by the stale-data rule).
"""
from __future__ import annotations


class PID:
    def __init__(self, kp: float, ki: float, kd: float, ts: float,
                 u_max: float = 12.0, n: float = 200.0):
        self.kp, self.ki, self.kd = kp, ki, kd
        self.ts = ts
        self.u_max = u_max
        self.n = n
        self.reset()

    def reset(self) -> None:
        self.integral = 0.0
        self.d = 0.0
        self.y_prev: float | None = None
        self.saturated = False

    def set_gains(self, kp: float, ki: float, kd: float) -> None:
        self.kp, self.ki, self.kd = kp, ki, kd

    def update(self, r: float, y: float, freeze_integrator: bool = False) -> float:
        e = r - y
        if self.y_prev is None:          # first sample: no derivative history yet
            self.y_prev = y
        dy = y - self.y_prev
        self.y_prev = y
        if self.n and self.n > 0:
            self.d = (self.d - self.kd * self.n * dy) / (1.0 + self.n * self.ts)
        else:
            self.d = -self.kd * dy / self.ts

        u_unsat = self.kp * e + self.integral + self.d
        u = max(-self.u_max, min(self.u_max, u_unsat))
        self.saturated = u != u_unsat

        winding_out = (u_unsat > self.u_max and e > 0) or (u_unsat < -self.u_max and e < 0)
        if not freeze_integrator and not winding_out:
            self.integral += self.ki * self.ts * e
        return u
