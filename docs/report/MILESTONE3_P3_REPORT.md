# ENME506 Project 6.2 — P3 Milestone 3: Networked TCP Integration

## Scope from the Recovery Plan

P3's Milestone 3 tasks are:
1. Integrate the reusable TCP link into the plant and controller programs (with P1/P2).
2. Measure round-trip time (RTT) using command sequence numbers and state acknowledgements (`seq` / `ack`).
3. Compare TCP with `TCP_NODELAY` enabled and disabled.

The shared protocol is unchanged. Commands remain `cmd` messages and plant measurements remain `state` messages. `state.ack = 0` means no command has yet been received.

## Files added

- `net/rtt.py`: bounded RTT sample tracker. The controller records `time.monotonic()` when sending each command; when a `state` acknowledges that command, elapsed time is recorded in milliseconds. This avoids needing synchronized clocks between laptops.
- `net/control_transport.py`: small P3 adapters for P2's controller (`TCPControllerTransport`) and P1's plant (`TCPPlantTransport`). They use the existing `TCPLink` / `TCPServerLink` and the existing message format.
- `benchmarks/tcp_nodelay_benchmark.py`: local echo benchmark that runs the same small JSON workload with `TCP_NODELAY=True` and `False`, then reports mean, median, p95, min and max RTT.
- `tests/test_rtt.py` and `tests/test_control_transport.py`: unit tests for RTT matching and a local controller-to-plant exchange.

## Integration contract for P1 and P2

### P2 — controller client

```python
from net.control_transport import TCPControllerTransport
from net.tcp_link import TCPTimeout, TCPLinkError

transport = TCPControllerTransport("127.0.0.1", 5000,
                                   timeout=0.02, tcp_nodelay=True)
transport.connect()
try:
    # Inside P2's existing 100 Hz control loop:
    transport.send_command(voltage_command, mode="speed")
    try:
        state, rtt_ms = transport.receive_state()
        # Feed state['omega'] or state['theta'] to the existing PID logic.
        # Log rtt_ms when it is not None.
    except TCPTimeout:
        # A receive timeout is not a disconnect; continue the loop safely.
        pass
except TCPLinkError:
    # Handle a real transport failure / reconnect according to P2's policy.
    raise
finally:
    transport.close()
```

### P1 — plant server

```python
from net.control_transport import TCPPlantTransport
from net.tcp_link import TCPTimeout

transport = TCPPlantTransport("0.0.0.0", 5000,
                               timeout=0.02, tcp_nodelay=True)
transport.start()
try:
    transport.accept()
    # In P1's existing plant loop, apply each received command voltage.
    command = transport.receive_command()
    voltage = command["u"]
    # After updating/reading the motor model, publish its current state:
    transport.send_state(omega, theta, current, state_seq)
except TCPTimeout:
    # No message this cycle; keep the plant's scheduling policy.
    pass
finally:
    transport.close()
```

These are integration examples, not replacements for P1's motor model or P2's PID loop. The actual P1/P2 source files were not included in the supplied project bundle, so their application-specific code has not been edited or claimed as end-to-end integrated. P1/P2 should merge the adapters into their current files and agree the host/port in `config.yaml` before the two-laptop check.

## Run tests

From this directory:

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

Result during preparation: **18 tests passed**.

## Run TCP_NODELAY comparison

```bash
python -m benchmarks.tcp_nodelay_benchmark --samples 300 --rate-hz 100
```

The benchmark runs on one machine using loopback. It is a controlled code-level comparison, not evidence of Wi-Fi/Ethernet performance. For the project report, run it on the team's target network with a larger sample count and save the terminal output. Do not assume `TCP_NODELAY=True` must be faster in every environment; report the measured result.

## Verification boundary

Verified locally:
- Existing protocol and TCP tests pass.
- The controller and plant adapter exchange a valid command/state pair.
- The state acknowledgement is matched to the sent command and produces an RTT sample.
- The benchmark completes with both `TCP_NODELAY` settings.

Still required with the team:
- Merge adapters into the actual P1 `plant_server.py` and P2 `controller_client.py`.
- Confirm the shared IP address/port and `config.yaml` settings.
- Run the end-to-end loop at 100 Hz on the agreed machine/network.
- Collect a proper `TCP_NODELAY` ON/OFF comparison on the target network.
