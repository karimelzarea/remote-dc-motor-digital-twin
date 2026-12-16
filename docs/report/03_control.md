# 3. Controller design and delay margin (P2)

## 3.1 Plant seen by the controller

With J = 0.01 kg m², b = 0.1 N m s, K = 0.01 N m/A, R = 1 Ω and L = 0.5 H, the
voltage-to-speed transfer function is

  G_ω(s) = K / ((Js + b)(Ls + R) + K²) = 2 / (s² + 12 s + 20.02),

with poles at s = −2.0 and s = −10.0 and a DC gain of 0.0999 (rad/s)/V. Position adds an
integrator, G_θ(s) = G_ω(s)/s. Because of the small DC gain, the motor can reach at most
about 1.2 rad/s at the 12 V limit. We therefore use a speed setpoint of **0.5 rad/s** (≈ 5 V
in steady state) for all experiments. At 1.0 rad/s the steady state needs 10 V, which
leaves only 2 V of headroom and hides the delay effects behind saturation.

## 3.2 Discrete PID (controller/pid.py)

The controller runs every Ts = 10 ms:

  u[k] = Kp e[k] + I[k] + D[k],  I[k+1] = I[k] + Ki Ts e[k],
  D[k] = (D[k−1] − Kd N (y[k] − y[k−1])) / (1 + N Ts).

Design choices:

* **Derivative on the measurement**, not the error, so a setpoint step gives no
  derivative kick.
* **Derivative filter** with pole N = 200 rad/s (backward Euler). A pure derivative cannot
  be implemented on sampled data.
* **Saturation** at ±12 V.
* **Anti-windup by conditional integration**: the integrator stops while the output is
  saturated and the error would push it further into saturation. Without this, the
  start of every step (Kp · 0.5 = 50 V requested) would wind the integrator up and cause
  a large overshoot.
* **Stale-data rule** (networked controller): if the newest state is older than 50 ms
  (5 samples), the PID still runs on the last state but the integrator is frozen. After
  500 ms without data the output is set to 0 V. The plant has the same 500 ms watchdog.
  Out-of-order states (UDP) are discarded using their sequence number.

| Loop | Kp | Ki | Kd | N |
|---|---|---|---|---|
| Speed (MS1 design, kept) | 100 | 200 | 10 | 200 |
| Position (retuned in MS4) | 60 | 2 | 20 | 200 |

The MS1 position gains (100, 20, 10) gave only 23° of phase margin and 16 % overshoot.
The retuned gains keep the same crossover (≈ 4.1 rad/s) but raise the phase margin to
56°, and the overshoot drops to 0.5 %.

## 3.3 Delay margin: from 87 ms to 68 ms

A round-trip delay τ adds a phase lag of ωτ at every frequency. The loop becomes unstable
when that lag uses up the phase margin at the crossover frequency, so τ_max = PM / ω_c.
Table 3.1 shows how the prediction changes as each feature of the real implementation is
included (`controller/delay_margin.py`, Fig. `fig_bode_margin.png`).

**Table 3.1 – Predicted round-trip delay margin**

| Model | Speed: ω_c [rad/s] | PM [°] | τ_max [ms] | Position: τ_max [ms] |
|---|---|---|---|---|
| Ideal continuous PID (MS1, MATLAB) | 19.0 | 94.6 | **86.8** | 243.9 |
| + derivative filter N = 200 | 19.8 | 89.8 | 79.1 | 238.3 |
| + ZOH rule of thumb (−Ts/2) | – | – | 74.1 | 233.3 |
| **Exact sampled-data loop** (ZOH plant + PID as coded) | 20.4 | 79.2 | **67.9** | **227.8** |
| Local-loop simulation, smallest delay with sustained oscillation (2 ms grid) | – | – | **68** | **228** |

Three effects add phase lag that the MS1 MATLAB check left out:

1. The derivative filter adds about 5° of lag at the crossover.
2. The zero-order hold delays the applied voltage by Ts/2 = 5 ms on average.
3. The backward-difference derivative adds roughly another half sample of lag at ω_c.
   Near the crossover the controller is mostly derivative (C(j20) ≈ 100 + 190j), so this
   lag matters.

Together these take the margin from 86.8 ms to 67.9 ms. The exact discrete-time
analysis and the time-domain simulation agree to within the 2 ms simulation grid for both
loops. So we expect the networked speed loop to oscillate somewhere between the 60 ms and
80 ms runs of the E2 sweep, not at 80–87 ms as the MS1 plan assumed. Section 7 compares this
with the measurements.

Because u is limited to ±12 V, "unstable" here does not mean that the speed grows without
bound. The loop goes into a **limit cycle**: u swings between the rails and ω oscillates
around the setpoint. A run is therefore classified as *oscillating* when it never settles
into the 2 % band, or when u still varies by more than 2 V peak-to-peak in the last
1.5 s (`analysis/metrics.py`).

## 3.4 Delay-robust gains (E6)

The MS1 speed gains reach a high crossover (20 rad/s) mainly through Kd. That buys little
speed, because a 0.5 rad/s step saturates the voltage at the start anyway. A lower-bandwidth
design, **Kp = 40, Ki = 100, Kd = 2**, has ω_c = 6.5 rad/s and PM = 68.8°. Its predicted delay
margin is **185 ms**, 2.7 times larger. In simulation it is also faster at 0 ms (settling
0.52 s instead of 1.08 s, overshoot 1.9 %), because it spends less time saturated. The price
is a slower small-signal response and weaker rejection of fast disturbances. E6 tests both
gain sets across the delay sweep.

## 3.5 Measured onset of instability vs prediction (MS5)

The E2 sweep uses 20 ms steps, which only places the onset between the 40 ms runs (stable,
measured RTT 44–50 ms) and the 60 ms runs (oscillating, RTT 63–71 ms). This holds in both
data sets in the repository, the 13 Dec runs in `experiments/data/` and the 15 Dec re-run in
`logs/experiments/`: every 40 ms run is stable and every 80 ms and 100 ms run oscillates. To
compare the measurement with the 67.9 ms prediction more closely, we ran the networked speed
loop again in 2–4 ms steps around the margin. Each run lasted 10 s instead of 6 s, so that a
slowly decaying response near the margin is not mistaken for a sustained oscillation.

**Table 3.2 – Fine delay sweep around the margin (speed loop, default gains, 10 s runs)**

| Added delay [ms] | Runs | Measured RTT [ms] | Result | u peak-to-peak, last 1.5 s [V] |
|---|---|---|---|---|
| 46 | UDP ×1 | 48 | stable | 0.0 |
| 50 | UDP ×1 | 54 | stable | 0.0 |
| 54 | UDP ×1 | 58 | stable | 0.0 |
| 56 | UDP ×2, TCP ×1 | 58–62 | stable (3/3) | 0.0–0.2 |
| 58 | UDP ×2, TCP ×1 | 60–69 | 2 of 3 oscillating | 0.0–2.9 |
| 60 | UDP ×2, TCP ×1 | 68–70 | 1 of 3 oscillating | 0.1–2.4 |
| 62 | UDP ×2, TCP ×1 | 64–71 | oscillating (3/3) | 14.6–17.0 |
| 64 | UDP ×1 | 70 | oscillating | 2.6 |

**Result.** Every run up to 56 ms of added delay settles, and every run from 62 ms on
oscillates. At 62 ms the oscillation is a full limit cycle, with u swinging 15–17 V
peak-to-peak. The runs at 58–60 ms sit exactly on the boundary: their oscillations are small
(2.3–2.9 V) and some repeats settle. The measured onset is therefore **58–62 ms of added delay,
or about 60–70 ms of measured RTT**. The sampled-data prediction of **67.9 ms** lies inside this
band. The MS1 continuous estimate of 86.8 ms lies well outside it, and so does the 80–87 ms the
project plan expected.

**Repeat of the sweep.** The raw logs behind Table 3.2 were not kept, so the sweep was repeated
on a second computer as experiment E7, with two TCP and two UDP runs at every delay. The logs
are in `experiments/data/E7/`.

**Table 3.3 – Repeated fine sweep (E7): number of oscillating runs**

| Added delay [ms] | Measured RTT [ms] | TCP | UDP | u peak-to-peak, last 1.5 s [V] |
|---|---|---|---|---|
| 46 | 48–56 | 0 of 2 | 0 of 2 | 0.0–0.0 |
| 50 | 52–58 | 0 of 2 | 0 of 2 | 0.0–0.0 |
| 54 | 57–63 | 0 of 2 | 0 of 2 | 0.0–0.2 |
| 56 | 61–66 | 0 of 2 | 2 of 2 | 0.0–2.3 |
| 58 | 62–64 | 1 of 2 | 1 of 2 | 1.1–3.3 |
| 60 | 62–70 | 0 of 2 | 1 of 2 | 0.1–14.5 |
| 62 | 65–71 | 2 of 2 | 1 of 2 | 1.8–19.3 |
| 64 | 67–73 | 2 of 2 | 2 of 2 | 5.5–18.8 |

All runs up to 54 ms settle and all runs at 64 ms oscillate. Between 56 and 62 ms the outcome
varies from run to run. The band is slightly wider than in Table 3.2, but it has a similar centre,
and the prediction of 67.9 ms again lies within the measured RTT of this band.

**Why the onset is a band and not a single number.** The plant publishes its state every
10 ms, independently of the controller's 10 ms tick. Depending on where these two clocks fall
relative to each other in a given run, the newest state is between 0 and 10 ms old when the
controller uses it. The true loop delay therefore varies by up to one sample between runs that
have the same added delay. This is also why the same added delay gives measured RTTs up to 9 ms
apart (for example 60 ms → 68–70 ms but 62 ms → 64–71 ms), and why the measured RTT alone does
not sort the runs perfectly into stable and oscillating. A ±5 ms spread around 67.9 ms matches
what was observed. Close to the margin the closed loop is barely damped, so whether a 10 s run
is classified as settled is also sensitive to small timing differences.

**Conclusion for the controller design.** The margin predicted from the exact sampled-data
model (Section 3.3) agrees with the measurement to within one sample period (10 ms). The
continuous model used in MS1 over-estimates the margin by about 20 ms. For a controller that
has to tolerate network delay, the delay margin should be computed from the sampled loop, with
the derivative filter and the zero-order hold included. To work reliably with more than about
55 ms of round-trip delay, the default gains need to be replaced, for example by the
delay-robust gains of Section 3.4.

The whole E7 sweep can be repeated with `python experiments/run_matrix.py --only E7`. To run a
single point, use two terminals:

    python plant/plant_server.py --duration 13 --quiet
    python controller/controller_client.py --protocol udp --delay-ms 58 --duration 10 --log logs/fine/udp_d58.csv
