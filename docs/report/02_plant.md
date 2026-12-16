# 2. Plant model, validation and plant server (P1)

## 2.1 Role of the plant in the digital twin

The plant is a software DC motor that behaves like a real one, in real time, at the far end of the network. The controller never sees the motor directly: it only sends voltage commands and receives speed, position and current measurements over TCP or UDP. Every effect of network delay, jitter and loss in our experiments is therefore measured against this model.

The plant work (P1) has three parts: a mathematical model of the motor, a Python implementation validated against MATLAB, and a plant server that runs the model in real time behind the network.

## 2.2 Mathematical model

An armature-controlled DC motor is an electrical circuit coupled to a rotating mass through the motor constant K. Kirchhoff's voltage law around the armature gives the electrical equation, where the back-EMF Kω opposes the supply voltage V:

```latex
L\frac{di}{dt} + R\,i = V - K\,\omega
```

Newton's second law for rotation gives the mechanical equation, where the motor torque Ki drives the rotor against viscous friction bω:

```latex
J\frac{d\omega}{dt} + b\,\omega = K\,i, \qquad \frac{d\theta}{dt} = \omega
```

The states are the three quantities that store energy or memory: position θ, speed ω (kinetic energy of the rotor) and current i (magnetic energy of the inductor). With the voltage V as input, the state-space model is:

```latex
\dot{\mathbf{x}} = \begin{bmatrix}0 & 1 & 0\\ 0 & -\frac{b}{J} & \frac{K}{J}\\ 0 & -\frac{K}{L} & -\frac{R}{L}\end{bmatrix}\mathbf{x} + \begin{bmatrix}0\\0\\ \frac{1}{L}\end{bmatrix}V, \qquad \mathbf{x} = \begin{bmatrix}\theta\\ \omega\\ i\end{bmatrix}
```

The output matrix selects what is measured: C = \[0 1 0\] for speed and C = \[1 0 0\] for position. The feedthrough D is 0, because the voltage reaches the speed only through the current and the inertia, never instantly.

Taking Laplace transforms with zero initial conditions and eliminating I(s) gives the transfer functions:

```latex
G_\omega(s) = \frac{\Omega(s)}{V(s)} = \frac{K}{(Js+b)(Ls+R)+K^2}, \qquad G_\theta(s) = \frac{\Theta(s)}{V(s)} = \frac{G_\omega(s)}{s}
```

The K² term is the back-EMF feedback loop inside the motor itself.

## 2.3 Parameters

We use the standard benchmark DC motor from the University of Michigan Control Tutorials for MATLAB, so the values are widely used and easy to verify. The supply limit of ±12 V is applied in the plant as actuator saturation.

| Symbol | Meaning | Value | Unit |
| --- | --- | --- | --- |
| J | Rotor inertia | 0.01 | kg·m² |
| b | Viscous friction | 0.1 | N·m·s |
| K | Torque / back-EMF constant | 0.01 | N·m/A |
| R | Armature resistance | 1 | Ω |
| L | Armature inductance | 0.5 | H |
| V\_max | Supply voltage limit | 12 | V |

The electrical time constant L/R is 0.5 s and the mechanical one J/b is 0.1 s. A real small motor usually has L in millihenries, so its electrical part is much faster. The benchmark values give a slower plant, which suits this project: with a 100 Hz controller, network delays of tens of milliseconds have a clearly visible effect on the response.

## 2.4 Open-loop analysis

With these parameters the speed transfer function becomes a stable, overdamped second-order system:

```latex
G_\omega(s) = \frac{2}{s^2 + 12s + 20.02}
```

| Result (MATLAB) | Speed | Position |
| --- | --- | --- |
| Poles | −2.003, −9.997 | 0, −2.003, −9.997 |
| DC gain | 0.0999 (rad/s)/V | ∞ |
| Rise time | 1.12 s | not defined |
| Settling time (2 %) | 2.0 s | not defined |
| Overshoot | 0 % | not defined |

Both speed poles are real and negative, so the speed settles without oscillation; the slow pole at −2 dominates, giving a settling time of about 4/2 = 2 s. The DC gain follows from s = 0: K/(bR + K²) = 0.0999 (rad/s)/V.

Position adds an integrator (a pole at s = 0). Under a constant voltage the motor settles at a constant speed, so the angle ramps without limit: the DC gain is infinite and MATLAB's stepinfo returns NaN because there is no final value. This is why position control needs a feedback controller.

![Open-loop speed and position response to a 1 V step](figures/fig_open_loop.png)

*Open-loop response to a 1 V step, computed with the validated Python model (`analysis/make_figures.py`).*

## 2.5 Python implementation

The model is implemented in plant/motor\_model.py as a MotorModel class holding the same A and B matrices as the MATLAB model. The voltage is clipped to ±12 V before each step. The state is advanced with a fixed step h = 1 ms using two methods:

- **Forward Euler** takes the slope at the start of the step:

```latex
\mathbf{x}_{n+1} = \mathbf{x}_n + h\,f(\mathbf{x}_n, V_n), \qquad f(\mathbf{x}, V) = A\mathbf{x} + BV
```

- **Fourth-order Runge–Kutta (RK4)** samples the slope four times per step and takes a weighted average, which is far more accurate for the same h:

```latex
\mathbf{x}_{n+1} = \mathbf{x}_n + \frac{h}{6}\left(k_1 + 2k_2 + 2k_3 + k_4\right)
```

RK4 is the method used in the plant server.

**Real-time pacing.** Network delay is real time, so the motor must also evolve in real time: one simulated second must take one real second. Windows sleep calls are imprecise (a 1 ms sleep can last about 15 ms), so the loop does not rely on them. Instead it reads the wall clock each pass and runs as many 1 ms steps as needed to catch up. A test run of motor\_model.py simulated 2.001 s in 2.002 s of real time (Linux; repeat it on the demo laptop).

## 2.6 Validation against MATLAB

The Python model matches the MATLAB reference with a maximum error far below the 1 % target for both integration methods. MATLAB's step response of Gω(s) to a 1 V step, sampled every 1 ms from 0 to 3 s, was exported to matlab\_ref\_speed\_step.csv. The Python model was driven with the same input and time step, and the two speed curves were compared point by point, with the error expressed as a percentage of the final speed (0.0999 rad/s).

| Method | Maximum error (% of final speed) | Target | Result |
| --- | --- | --- | --- |
| Forward Euler | 0.044 | < 1 % | Pass |
| RK4 | 7.7 × 10⁻¹⁰ | < 1 % | Pass |

The three curves lie on top of each other. Euler's small error comes from using only the slope at the start of each step; RK4 matches MATLAB to numerical precision.

![Python Euler and RK4 vs the MATLAB reference, 1 V step](../../plant/validation.png)

During validation a first reference file was shifted up by exactly 1 rad/s. The cause was a feedthrough D = 1 in the MATLAB script, which adds the 1 V input directly to the output; setting D = 0 (the physically correct value) fixed it.

## 2.7 Plant server

The plant server (plant/plant\_server.py) runs the validated MotorModel in real time and exchanges messages with the controller over TCP and UDP at the same time, so the controller can use either transport. All settings (motor parameters, time steps, ports, voltage limit, watchdog) come from config.yaml. Each 1 ms the server:

1. **Reads new commands.** Only a command with a higher seq than the last one applied is used; older or duplicated commands, which UDP can deliver late, are ignored.
2. **Holds the voltage (zero-order hold).** The last command's voltage u stays applied until a newer command arrives.
3. **Steps the motor** with one RK4 step of h = 1 ms, catching up with the wall clock as described above.
4. **Publishes the state every 10 ms (100 Hz)** on the transport that sent the last command: {type: state, seq, t\_send, omega, theta, i, ack}. The plant's own seq starts at 1, and ack is the seq of the newest command applied (0 = no command yet), which lets the controller measure the round-trip time.

The plant always sends both ω and θ, so position mode needs no change in the plant: the controller chooses which output to control.

**Safety and experiment features**

- **Watchdog.** If no command arrives for watchdog\_ms, the voltage is set to 0 V, so the motor stops if the controller crashes. watchdog\_ms is 500 ms. It must be longer than the largest delay tested (100 ms plus jitter), otherwise it would cut the motor during the delay experiments.
- **New run after a restart.** Each controller numbers its commands from 1. If the seq drops while commands are still arriving, the packet is old (UDP can reorder) and is ignored. If the seq drops after the plant has heard no accepted command for longer than the watchdog time, a new controller has started, so the motor is reset to rest and the new commands are accepted. The rule does not depend on seq = 1 itself, because that first packet can be lost. The plant's own state seq keeps counting through a reset, so the controller does not mistake new states for old ones.
- **Load disturbance.** The option --load-step T,TORQUE applies a load torque step at T seconds after the run starts, to demonstrate how the closed loop rejects a disturbance.

The plant server was written by P6 for early integration; P1 owns it and reviewed it.

### Disturbance results

**Open loop.** With a constant 1 V and a load step of 0.005 N·m at 3 s, the speed falls from 0.0999 to 0.0500 rad/s, as the steady-state equation ω = (KV/R − T_L)/(b + K²/R) predicts.

![Open-loop load disturbance at 1 V](figures/fig_disturbance.png)

**Closed loop.** With P2's controller at 0.5 rad/s and a load step of 0.01 N·m at 3 s, the speed dips to 0.465 rad/s and is back within 2 % by 3.26 s. The controller raises the voltage from 5.0 V to 6.0 V, against 6.005 V in theory.

![Closed-loop load disturbance at 0.5 rad/s](figures/fig_disturbance_closed_loop.png)
