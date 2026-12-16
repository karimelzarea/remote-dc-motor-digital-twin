# 1. Introduction, architecture and protocol (P6; protocol part with P3)

## 1.1 Introduction

In networked control the controller and the process are on different machines, and the
network becomes part of the feedback loop. Every millisecond of delay costs phase margin;
lost or late messages leave the controller acting on old data. This project builds a
**software digital twin** of a DC motor whose speed or position controller is connected to
the motor only through a TCP or UDP link. We use it to answer three questions:

1. How much round-trip delay can the PID loop tolerate, and can we predict it?
2. How do TCP and UDP differ under delay, jitter and packet loss?
3. What can the controller do to stay safe when data is late or missing?

## 1.2 Architecture

```
 ┌────────────── laptop A ──────────────┐        ┌──────────────── laptop B ────────────────┐
 │ plant_server.py                      │  cmd   │ controller_client.py                     │
 │  MotorModel (RK4, h = 1 ms, real     │◄───────│  PID (Ts = 10 ms), stale-data rule       │
 │  time), ZOH on u, watchdog           │ state  │  ImpairedLink: delay / jitter / loss     │
 │  publishes state at 100 Hz           │───────►│  TCP or UDP (one line in config.yaml)    │
 │  TCP :5010 and UDP :5001             │        │      │ ui_telemetry :5002  ▲ ui_config   │
 └──────────────────────────────────────┘        │      ▼                     │ :5003       │
                                                  │  digital-twin UI (P5)                    │
                                                  └──────────────────────────────────────────┘
```

* **Plant** (`plant/plant_server.py`): integrates P1's validated model in real time,
  applies the newest command with a zero-order hold, and sends the state every 10 ms.
  It listens on TCP and UDP at the same time, so the transport can be switched live.
* **Controller** (`controller/controller_client.py`): runs the PID every 10 ms on the
  newest state and sends the command back.
* **Impairment layer** (`net/impairment.py`): sits inside the controller's link and
  delays, jitters or drops messages in both directions. Delay is given as round trip
  (half each way). TCP keeps message order, and a lost TCP segment blocks the stream for
  one retransmission timeout (200 ms), which models head-of-line blocking. UDP simply
  loses the message, and jitter can reorder datagrams.
* **Configuration** (`config.yaml`): ports, rates, gains and impairments are kept in one
  file and can be overridden from the command line or changed live through `ui_config`.

## 1.3 Protocol

All messages are JSON. On TCP each message is one line, and malformed lines are skipped.
On UDP each message is one datagram. Messages carry a sequence number and a sender
timestamp:

| Message | Direction | Fields |
|---|---|---|
| `cmd` | controller → plant | seq, t_send, u, mode |
| `state` | plant → controller | seq, t_send, omega, theta, i, ack |
| `ui_telemetry` | controller → UI | seq, t_send, r, omega, theta, u, error, rtt_ms, sent, received, lost |
| `ui_config` | UI → controller | seq + any of mode, protocol, setpoint, delay_ms, jitter_ms, loss_percent |

Command seq starts at 1. `ack` is the seq of the last command the plant applied (0 = none).
The controller measures **RTT from seq/ack** on its own clock, so the two laptops need no
clock synchronisation. The measured RTT includes up to 10 ms of waiting at the plant
before its next publish. **Sequence numbers** detect loss and reordering: both sides apply
only messages newer than the last one applied. TCP_NODELAY is enabled so Nagle's algorithm
does not hold back the small 10 ms messages.
