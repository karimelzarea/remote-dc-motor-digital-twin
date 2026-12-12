import time
import numpy as np


class MotorModel:
    """DC motor: same A and B as the MATLAB model. State x = [theta, omega, i]."""

    def __init__(self, J=0.01, b=0.1, K=0.01, R=1.0, L=0.5, V_max=12.0):
        self.A = np.array([[0, 1,     0   ],
                           [0, -b/J,  K/J ],
                           [0, -K/L, -R/L ]])
        self.B = np.array([0, 0, 1/L])
        self.V_max = V_max
        self.x = np.zeros(3)          # motor starts at rest

    def f(self, x, V):
        """State equation: x_dot = A x + B V"""
        return self.A @ x + self.B * V

    def step_euler(self, V, h):
        V = np.clip(V, -self.V_max, self.V_max)
        self.x = self.x + h * self.f(self.x, V)

    def step_rk4(self, V, h):
        V = np.clip(V, -self.V_max, self.V_max)
        x = self.x
        k1 = self.f(x, V)
        k2 = self.f(x + h/2 * k1, V)
        k3 = self.f(x + h/2 * k2, V)
        k4 = self.f(x + h   * k3, V)
        self.x = x + h/6 * (k1 + 2*k2 + 2*k3 + k4)

    @property
    def theta(self): return self.x[0]

    @property
    def omega(self): return self.x[1]

    @property
    def i(self): return self.x[2]


def run_realtime(model, duration=2.0, h=0.001, V=1.0):
    """Run the model so 1 simulated second takes 1 real second."""
    t0 = time.perf_counter()
    sim_t = 0.0
    while sim_t < duration:
        real_t = time.perf_counter() - t0
        while sim_t + h <= real_t:      # catch up to the wall clock
            model.step_rk4(V, h)
            sim_t += h
        time.sleep(0.0005)
    print(f'simulated {sim_t:.3f} s in {time.perf_counter() - t0:.3f} s real time, '
          f'final omega = {model.omega:.4f} rad/s')


if __name__ == '__main__':
    run_realtime(MotorModel())