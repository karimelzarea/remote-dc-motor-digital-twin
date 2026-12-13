# P4 — UDP Transport, Impairment Layer and Results

## 1. UDP transport and shared protocol integration

The P4 transport uses UDP datagrams and retains the P3 team's shared `net/protocol.py` as the authoritative message definition. The P3 module was taken from the supplied `P3_Milestone1_Ready.zip` and copied unchanged into this integrated package. P3 defines two exact schemas:

- Command: `type, seq, t_send, u, mode` (`mode` is `speed` or `pos`).
- State: `type, seq, t_send, omega, theta, i, ack`.

P4 adds `send_protocol()` and `receive_protocol()` methods. They call P3's `encode_message()` and `decode_message()` so schema validation is applied before transmission and after reception. No new fields are added and the shared protocol schema is not independently redefined.

## 2. Sequence and packet statistics

The reusable UDP link tracks sent and received datagrams, sequence gaps, late arrivals, out-of-order packets, duplicates and malformed messages. A gap is provisional: if the missing sequence arrives later, it is removed from the current missing count and recorded as out-of-order. A receiver cannot infer trailing losses from sequence gaps alone if no later packet arrives. For a fixed experiment, calculate loss as `100 * (sent - unique_received) / sent`.

## 3. Impairment layer

`impairment.py` is a bidirectional UDP proxy with configurable base one-way delay, uniform jitter and independent packet-drop probability in both directions. The JSON configuration reloads while the proxy is running. Set delay, jitter and loss to zero for baseline measurements.

## 4. Verification

Automated localhost tests cover UDP JSON round-trip and sequence accounting, exact P3 command and state message transmission/validation over UDP, and rejection of an invalid command containing an extra field. These are software-level localhost checks only; they do not establish two-laptop connectivity or control-loop performance.

## 5. Experimental results — pending team measurements

| Experiment | Condition | Sent | Unique received | Loss (%) | Mean RTT (ms) | Out-of-order | Repeat |
|---|---|---:|---:|---:|---:|---:|---:|
| E1 | 0 ms delay, 0 ms jitter, 0% loss | — | — | — | — | — | 1 / 2 |
| E2 | 0, 20, 40, 60, 80, 100 ms delay | — | — | — | — | — | 1 / 2 |
| E4 | 0, 5, 10, 20% loss | — | — | — | — | — | 1 / 2 |

The recovery plan specifies approximately five-second runs and two repeats. Populate this table only from actual team run logs; no performance values are fabricated here.

## 6. Remaining integration work

P4's UDP transport now validates and sends the exact P3 protocol. Full closed-loop integration and experiment measurements still require the P1 plant, P2 controller, P6 configuration/integration files, agreed ports and rates, and actual end-to-end runs. The P3 archive supplied for this integration contains the shared protocol and TCP echo tests, but not the plant/controller applications or team `config.yaml`.
