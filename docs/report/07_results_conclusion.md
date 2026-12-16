# 7. Results, discussion and conclusion (P6 + P2)

All experiments ran on one laptop over the loopback interface. Plant and controller were
separate processes talking over real TCP/UDP sockets. Each run lasts 6 s (10 s in
position mode) with a setpoint step at t = 0.5 s, and each run was repeated twice. Full
numbers are in `results_tables.md`, and everything can be regenerated with
`experiments/run_matrix.py` and `analysis/make_figures.py`.

## 7.1 E1 – Baseline

At 0 ms added delay the networked loop behaves like the local loop (Fig. `fig_e1_baseline.png`):

| | overshoot | settling (2 %) | rise | RTT mean |
|---|---|---|---|---|
| Local loop (no network) | 2.6 % | 1.08 s | 0.34 s | – |
| TCP | 2.7 % | 1.10 s | 0.34 s | 3–7 ms |
| UDP | 2.8 % | 1.10 s | 0.34 s | 2–6 ms |

The RMS difference between the networked and local speed traces is below 3 % of the
setpoint, and this is checked automatically in `tests/test_network.py`. On loopback the
RTT mainly consists of the 0–10 ms the plant waits before its next state publish.

## 7.2 E2 – Delay sweep: measured vs predicted

| Added delay [ms] | 0 | 20 | 40 | 60 | 80 | 100 |
|---|---|---|---|---|---|---|
| Measured RTT [ms] | 3–6 | 23–27 | 44–46 | 64–66 | 85–87 | 102–105 |
| Overshoot TCP / UDP [%] | 2.9 / 2.5 | 2.5 / 2.6 | 2.8 / 2.6 | 5.8 / 5.3 | 9.7 / 10.0 | 12.6 / 13.3 |
| Status TCP | stable | stable | stable | oscillating | oscillating | oscillating |
| Status UDP | stable | stable | stable | 1 of 2 oscillating | oscillating | oscillating |
| Local-loop prediction | stable | stable | stable | stable (just) | oscillating | oscillating |

The loop is clean up to 40 ms, and the onset of sustained oscillation falls at a
measured RTT of about **64–66 ms** (Fig. `fig_e2_delay_summary.png`). This agrees with
the sampled-data prediction of **67.9 ms** (Section 3.3). The real loop delay is the
added delay **plus** the 3–6 ms base RTT, so the "60 ms" runs actually ran at about
65 ms, right at the margin. That explains why one UDP repeat settled and the other did
not. The MS1 continuous estimate (86.8 ms) would have predicted all of these runs as
stable. **Sampling and the derivative filter cost about 19 ms of delay margin.** Beyond
the margin, u swings rail to rail (16–18 V peak-to-peak), so the instability shows up as
a bounded limit cycle and not a runaway. TCP and UDP behave the same here, because
without loss both deliver every message in order.

## 7.3 E3 – Jitter

At 40 ms base delay, jitter up to ±20 ms did not destabilise the loop over either
transport: overshoot stayed between 2.3 % and 3.3 %, and the 95th-percentile RTT over TCP rose
from 47 to 62 ms (Fig. `fig_e3_jitter.png`). With UDP, jitter
also reorders states: about 70 of 600 arrived late at ±10 ms and about 200 of 600 at ±20 ms.
The controller discarded them using their sequence numbers. Because it keeps only the newest
state, the mean RTT over UDP even fell, from 46 ms to 29 ms at ±20 ms. The loop reacts to
the *average* delay much more than to its spread, as long as the peak delay stays below
the margin.

## 7.4 E4 – Packet loss: the biggest TCP/UDP difference

| Loss | 0 % | 5 % | 10 % | 20 % |
|---|---|---|---|---|
| UDP | stable, 2.8 % | stable, 2.5 % | stable, 2.3 % | stable, 2.8 % |
| TCP | stable, 2.9 % | oscillating, 36 % | oscillating, 65 % | oscillating, 52 % |
| TCP RTT p95 [ms] | 9 | 226 | 304 | 359 |

UDP shrugs off even 20 % loss. A lost state simply means the controller uses the next
one 10 ms later, the newest state is never older than about 45 ms, and the stale-data
rule hardly triggers. TCP turns every loss into a **stall**. The lost segment is
retransmitted after the RTO, and every newer message waits behind it (head-of-line
blocking). The data reaching the controller is up to 210 ms old (Fig. `fig_e4_loss_traces.png`),
far beyond the 68 ms delay margin, so the loop oscillates. The stale-data rule freezes
the integrator during stalls and avoids windup, but it cannot fix 200 ms of missing
feedback. For control traffic, **fresh data matters more than complete data**, so UDP plus
sequence numbers is the better transport. Our TCP loss is emulated (200 ms RTO). A test
with a real loss tool (clumsy or `tc netem`) is P3's Should item, and real TCP may recover
faster with fast retransmit, but it still delivers in order.

## 7.5 E5 – Position mode

With the retuned gains, the position loop tracks a 1 rad step with 0.5 % overshoot and
settles in 1.65 s over both transports. At 100 ms it is still stable (3.2 % overshoot). At
200 ms it rings for the whole 10 s run, and at 250 ms it is in a full rail-to-rail limit
cycle, consistent with the predicted 228 ms margin. (At 200 ms the oscillation is still
decaying, so it counts as "oscillating" only because it does not settle within 10 s.) The
position loop tolerates three times more delay than the speed loop, because its crossover
frequency is five times lower.

## 7.6 E6 – Delay-robust gains

| Delay [ms] | 0 | 60 | 80 | 100 | 150 |
|---|---|---|---|---|---|
| Default 100/200/10 | stable, 2.9 % | oscillating | oscillating | oscillating | oscillating |
| Robust 40/100/2 | stable, 2.1 %, 0.78 s | stable, 2.8 % | stable, 5.4 % | stable, 7.9 % | ringing, 17.7 % |

The robust gains stay stable to at least 100 ms (predicted margin 185 ms) and even settle
faster at 0 ms (0.78 s instead of 1.12 s). At 150 ms (158 ms measured RTT) the loop is
close to its margin and still ringing at the end of the 6 s run, although u is nearly
quiet (1.3 V peak-to-peak). Lowering the bandwidth is the simplest way to make a
networked loop robust to delay.

## 7.7 Conclusion

* The digital twin works over both TCP and UDP. At zero added delay it reproduces the
  local loop within 3 %, and every setting can be changed live from the UI.
* The delay margin can be **predicted accurately, but only from the sampled-data model**:
  67.9 ms predicted against an onset at about 65 ms RTT measured. The continuous MS1
  estimate of 87 ms was 19 ms too optimistic.
* **UDP is the better transport for the control loop**: identical under pure delay, and far
  better under loss, where TCP's retransmission stalls destabilise the loop at only 5 % loss.
* The stale-data rule and the watchdogs keep the system safe when data stops, and
  lower-bandwidth gains (40/100/2) more than double the tolerable delay.

**Limitations and next steps:** all runs used loopback (the Wi-Fi two-laptop run still has
to be done, see `docs/two_laptop_test.md`). TCP loss was emulated, not real. Each setting
was repeated only twice, and both repeats used the same random impairment seed, so they
differ only in timing. Natural extensions are a Smith predictor or delay-compensating
controller, and adapting the gains to the measured RTT.
