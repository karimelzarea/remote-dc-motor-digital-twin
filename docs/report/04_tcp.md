# 4. TCP transport (P3)

## 4.1 Framing

TCP delivers a stream of bytes, not messages: one `recv()` can return half a message or
several at once. Each JSON message therefore ends with a newline. The receiver keeps a buffer,
cuts it at every newline and leaves the unfinished rest for the next read. A malformed line is
counted and skipped, so one bad message does not end the connection.

## 4.2 Non-blocking links

The controller has 10 ms per cycle and the plant 1 ms, so neither may wait for the network. In
`net/tcp_link.py` a reader thread receives and decodes messages into a queue, and the loop
collects whatever has arrived with `poll()`. `TcpClientLink` is the controller side and
`TcpServerLink` the plant side. The UDP link has the same four calls (`send`, `poll`,
`connected`, `close`), so the transport can be changed in one line of `config.yaml` or live
from the UI.

## 4.3 Nagle's algorithm

By default TCP may hold back a small segment until earlier data is acknowledged. Our messages
are small and sent every 10 ms, so `TCP_NODELAY` is enabled on both sides.
`benchmarks/tcp_nodelay_benchmark.py` compares both settings. The comparison between two
laptops has not been run yet; a loopback run says little about a real network.

## 4.4 Round-trip time

Each state carries `ack`, the number of the newest command the plant has applied. When a
command is acknowledged for the first time, the controller subtracts its send time from the
arrival time. Both times come from the controller's own clock, so the laptops need no clock
synchronisation. The value includes up to 10 ms of waiting before the plant's next publish.

## 4.5 Recovery after a restart

If the connection drops, the client reconnects in the background, retrying every 0.1 s. The
controller's output is 0 V from 500 ms without data until states arrive again. A restarted
plant numbers its states from 1 again, so the controller accepts lower numbers after such a
gap. `tests/test_restart.py` stops and restarts each program over TCP and UDP and checks that
the motor returns to its setpoint.

## 4.6 Behaviour under loss

TCP delivers everything in order. A lost segment holds back all newer messages until it has
been retransmitted (head-of-line blocking). Section 7.4 shows the effect on the control loop.
