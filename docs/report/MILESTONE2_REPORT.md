# P3 — Milestone 2: Local closed loop + standalone TCP link

## Objective
Convert the Milestone 1 TCP echo implementation into a reusable TCP transport component that can be integrated by the plant and controller programs in later milestones.

## Work completed in this P3 package
1. Implemented reusable `TCPLink` client methods: `connect()`, `send()`, `receive()`, `reconnect()` and `close()`.
2. Implemented `TCPServerLink` for the server-side endpoint and standalone/fake-plant testing.
3. Used newline-delimited JSON framing through the shared `TCPFrameDecoder`; multiple messages can be handled even when TCP combines or splits byte chunks.
4. Enabled `TCP_NODELAY` by default, with a constructor option to disable it for later comparison.
5. Added socket timeouts and clear transport exceptions; malformed complete frames are skipped while subsequent valid frames remain processable.
6. Extended the shared protocol validator with the `ui_telemetry` message specified in the Recovery Plan.

## Interface decisions taken from the project documents
- Command and state message fields remain as specified in the original Project Plan.
- Sequence numbers start at 1.
- `ack = 0` means no command has yet been received.
- `ui_telemetry` contains `seq`, `t_send`, `r`, `omega`, `theta`, `u`, `error`, `rtt_ms`, `sent`, `received`, and `lost`.

## Verification
Run:
```bash
python -m unittest discover -s tests -p 'test_*.py' -v
```
The included tests cover protocol behavior, multi-message TCP exchange, framing across messages, malformed-line skipping, and clean failure when sending without a connection.

## Not claimed as complete
- Integration with P1's actual motor plant and P2's controller is a later networked-loop task.
- A two-physical-laptop test must be performed on the team's network and evidenced with screenshots.
- A real packet-loss / `clumsy` experiment is listed later in the Recovery Plan, not as a Milestone 2 requirement.
- This document describes the included implementation; attach actual test output from the target machines before submission.
