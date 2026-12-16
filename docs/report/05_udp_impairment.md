# 5. UDP transport and impairment layer (P4)

## 5.1 UDP transport

UDP keeps message boundaries, so each JSON message is one datagram and needs no framing. There
is no connection: the plant replies to the address that sent the last valid message. A reader
thread fills a queue that the control loop empties with `poll()`, as for TCP
(`net/udp_link.py`).

On Windows, sending to a port that nobody listens on makes the next receive call fail with
`ConnectionResetError`. The link turns this report off and keeps reading; otherwise the plant
would stop hearing new controllers.

## 5.2 Sequence numbers and packet statistics

UDP can lose and reorder datagrams. `SeqTracker` compares each sequence number with the newest
one seen:

* a higher number is accepted, and any gap is added to the *lost* count;
* a lower number is counted as *reordered*, taken off the lost count and discarded, because a
  newer state has already been used.

Losses at the very end of a run cannot be seen, because no later message reveals the gap.

## 5.3 Impairment layer

`net/impairment.py` wraps the controller's link and impairs both directions:

| Setting | Effect |
|---|---|
| `delay_ms` | Added round-trip delay, half in each direction |
| `jitter_ms` | Uniform random offset of ± this value on each one-way delay, never below 0 |
| `loss_percent` | Probability of losing each message, in each direction |

The two transports react as they would in a real network. Over UDP a lost message is gone and
jitter can change the order. Over TCP the order is kept, and a lost message arrives one
retransmission timeout later (200 ms) with all newer messages queued behind it. This TCP loss
is an emulation with a fixed timeout, not real packet loss. All settings can be changed while
the loop runs.

## 5.4 Measurements (UDP)

| Experiment | Condition | Sent | Received | Lost | Observed loss [%] | Reordered | Mean RTT [ms] |
|---|---|---|---|---|---|---|---|
| E1 | baseline | 600 / 600 | 599 / 599 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 8.7 / 2.4 |
| E2 | 0 ms delay | 600 / 600 | 598 / 599 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 10.2 / 1.8 |
| E2 | 20 ms delay | 600 / 600 | 597 / 597 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 23.5 / 22.7 |
| E2 | 40 ms delay | 600 / 600 | 595 / 595 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 44.1 / 47.6 |
| E2 | 60 ms delay | 600 / 600 | 593 / 593 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 63.5 / 68.1 |
| E2 | 80 ms delay | 600 / 600 | 591 / 591 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 82.1 / 87.4 |
| E2 | 100 ms delay | 600 / 600 | 589 / 589 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 101.8 / 103.1 |
| E3 | 40 ms ± 0 ms jitter | 600 / 600 | 595 / 595 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 43.9 / 48.2 |
| E3 | 40 ms ± 5 ms jitter | 600 / 600 | 595 / 595 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 42.9 / 44.4 |
| E3 | 40 ms ± 10 ms jitter | 600 / 600 | 595 / 595 | 0 / 0 | 0.0 / 0.0 | 69 / 73 | 39.3 / 39.5 |
| E3 | 40 ms ± 20 ms jitter | 600 / 600 | 596 / 596 | 2 / 2 | 0.3 / 0.3 | 200 / 201 | 29.3 / 29.5 |
| E4 | 0 % loss | 600 / 600 | 599 / 599 | 0 / 0 | 0.0 / 0.0 | 0 / 0 | 7.1 / 4.6 |
| E4 | 5 % loss | 600 / 600 | 562 / 562 | 37 / 37 | 6.2 / 6.2 | 0 / 0 | 7.3 / 4.1 |
| E4 | 10 % loss | 600 / 600 | 546 / 537 | 52 / 62 | 8.7 / 10.4 | 0 / 0 | 7.6 / 1.6 |
| E4 | 20 % loss | 600 / 600 | 486 / 486 | 112 / 112 | 18.7 / 18.7 | 0 / 0 | 3.8 / 7.1 |

*Source: `experiments/data/`, two repeats (rep 1 / rep 2), 6 s runs on one laptop. Lost and
observed loss count the plant → controller direction.*

With no emulated loss, no datagram was lost on loopback. The slightly lower received count at
long delays is the states still in transit when the run ended. At 5, 10 and 20 % emulated loss,
the observed loss stays close to the setting. Section 7 discusses the effect on control.

## 5.5 Verification

`tests/test_network.py` checks the added one-way delay, the UDP loss rate, and that TCP keeps
every message in order under jitter and loss. `tests/test_restart.py` checks recovery when
either program restarts.
