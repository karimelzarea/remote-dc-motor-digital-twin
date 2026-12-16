# ENME506 Project 6.2 — P3 Milestone 3: Networked TCP Integration

## Scope from the Recovery Plan

P3's Milestone 3 tasks are:
1. Integrate the reusable TCP link into the plant and controller programs (with P1/P2).
2. Measure round-trip time (RTT) using command sequence numbers and state acknowledgements (`seq` / `ack`).
3. Compare TCP with `TCP_NODELAY` enabled and disabled.

The shared protocol is unchanged. Commands remain `cmd` messages and plant measurements remain `state` messages. `state.ack = 0` means no command has yet been received.

## Files added

- `net/rtt.py`: bounded RTT sample tracker. The controller records `time.monotonic()` when sending each command; when a `state` acknowledges that command, elapsed time is recorded in milliseconds. This avoids needing synchronized clocks between laptops.
- `net/tcp_link.py`: `TcpClientLink` (controller) and `TcpServerLink` (plant), the non-blocking links used by the two programs, next to the blocking `TCPLink` / `TCPServerLink` from Milestone 2.
- `benchmarks/tcp_nodelay_benchmark.py`: local echo benchmark that runs the same small JSON workload with `TCP_NODELAY=True` and `False`, then reports mean, median, p95, min and max RTT.
- `tests/test_rtt.py`, `tests/test_tcp_link.py`, `tests/test_network.py` and `tests/test_restart.py`: RTT matching, framing, the networked loop, and recovery after either program restarts.

## Integration into the plant and controller

Both programs use the same four calls: `send()`, `poll()`, `connected` and `close()`. A reader thread receives and decodes messages, so neither the 100 Hz controller loop nor the 1 ms plant loop ever waits for the network. `controller/controller_client.py` uses `TcpClientLink`, and `plant/plant_server.py` uses `TcpServerLink`. The controller measures RTT from `seq` / `ack` in its own `_read_states()`; `net/rtt.py` is the standalone version of the same method.

If the connection drops, `TcpClientLink` reconnects in the background. Until it succeeds, the controller's watchdog holds the output at 0 V.

## Run tests

From this directory:

```bash
python -m pytest -q
```

The whole suite passes.

## Run TCP_NODELAY comparison

```bash
python -m benchmarks.tcp_nodelay_benchmark --samples 300 --rate-hz 100
```

The benchmark runs on one machine using loopback. It is a controlled code-level comparison, not evidence of Wi-Fi/Ethernet performance. For the project report, run it on the team's target network with a larger sample count and save the terminal output. Do not assume `TCP_NODELAY=True` must be faster in every environment; report the measured result.

## Verification boundary

Verified on one machine: the test suite, the 100 Hz loop over TCP, and recovery after a plant or controller restart.

Still required on the team's network: the two-laptop run (`docs/two_laptop_test.md`) and a `TCP_NODELAY` ON/OFF comparison between two laptops.
