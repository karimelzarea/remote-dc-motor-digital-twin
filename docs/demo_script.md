# Demo script (about 5 minutes)

Prepare: plant and controller running (`python plant/plant_server.py`,
`python controller/controller_client.py`), UI open. Backup: demo video in `docs/`.

1. **Architecture (30 s)**: two programs, plant (1 ms model) and controller (10 ms PID),
   JSON messages over TCP or UDP, UI fed by `ui_telemetry`.
2. **Baseline (45 s)**: setpoint step 0 → 0.5 rad/s. Point out ~3 % overshoot, ~1.1 s settling,
   RTT ≈ 3–5 ms in the UI. Same as the local loop.
3. **Delay (90 s)**: delay slider to 40 ms, step the setpoint: still fine. 60 ms: more ringing.
   **80 ms, then step the setpoint**: the voltage swings rail to rail, sustained oscillation.
   Say: "predicted margin 87 ms for the ideal PID, 68 ms for our sampled controller; measured
   onset between 60 and 80 ms." (A delay change at steady state grows slowly, so always
   step the setpoint after changing the delay.)
4. **Loss (60 s)**: delay 0, loss 20 %. UDP: small dips, keeps going (stale-data rule).
   Switch protocol to TCP: stalls of ~200 ms (retransmission, head-of-line blocking).
5. **Position mode (45 s)**: mode → position, setpoint 1 rad: shaft animation turns 1 rad, no overshoot.
6. **Optional**: plant with `--load-step 3,0.02` shows disturbance rejection.
