"""Network impairment layer (owner: P4; this version written by P6 for integration).

Wraps any link (TCP or UDP) on the controller side and adds, in BOTH directions:
  * delay   - delay_ms is the added ROUND-TRIP delay, so each direction gets delay_ms / 2
  * jitter  - each one-way delay gets a uniform random offset in [-jitter_ms, +jitter_ms]
              (clipped so the delay never goes below 0)
  * loss    - each message is lost with probability loss_percent / 100

TCP and UDP react differently to the same impairment, as in a real network:
  * UDP: a lost message is gone; jitter can deliver messages out of order.
  * TCP: order is always kept. A lost segment is retransmitted after one RTO
    (tcp_rto_ms), and every message behind it waits too (head-of-line blocking).

All settings can be changed while running with set_params() (used by ui_config).
The wrapped link keeps the same interface: send(), poll(), connected, close().
"""
from __future__ import annotations

import collections
import heapq
import itertools
import random
import threading
import time


class ImpairedLink:
    TICK_S = 0.0005   # scheduler resolution (0.5 ms)

    def __init__(self, link, protocol: str, delay_ms: float = 0.0, jitter_ms: float = 0.0,
                 loss_percent: float = 0.0, tcp_rto_ms: float = 200.0, seed: int | None = None):
        self.link = link
        self.protocol = protocol
        self.tcp_rto_ms = tcp_rto_ms
        self._rng = random.Random(seed)
        self._lock = threading.Lock()
        self._out: list = []                  # heap of (due, n, msg) to send
        self._in: list = []                   # heap of (due, n, msg) to deliver
        self._ready = collections.deque()
        self._n = itertools.count()
        self._last_due = {"out": 0.0, "in": 0.0}   # TCP keeps order per direction
        self._closed = threading.Event()
        self.dropped = {"out": 0, "in": 0}
        self.set_params(delay_ms, jitter_ms, loss_percent)
        threading.Thread(target=self._run, daemon=True).start()

    # ---- settings -------------------------------------------------------------
    def set_params(self, delay_ms=None, jitter_ms=None, loss_percent=None) -> None:
        with self._lock:
            if delay_ms is not None:
                self.delay_ms = max(0.0, float(delay_ms))
            if jitter_ms is not None:
                self.jitter_ms = max(0.0, float(jitter_ms))
            if loss_percent is not None:
                self.loss_percent = min(100.0, max(0.0, float(loss_percent)))

    @property
    def params(self) -> dict:
        return {"delay_ms": self.delay_ms, "jitter_ms": self.jitter_ms,
                "loss_percent": self.loss_percent}

    # ---- link interface -------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self.link.connected

    def send(self, msg: dict) -> bool:
        if not self.link.connected:
            return False
        self._schedule("out", msg, time.perf_counter())
        return True

    def poll(self) -> list[dict]:
        out = []
        while self._ready:
            out.append(self._ready.popleft())
        return out

    def close(self) -> None:
        self._closed.set()
        self.link.close()

    # ---- internals ------------------------------------------------------------
    def _schedule(self, direction: str, msg: dict, t_arrival: float) -> None:
        with self._lock:
            one_way = self.delay_ms / 2.0
            if self.jitter_ms > 0:
                one_way += self._rng.uniform(-self.jitter_ms, self.jitter_ms)
            due = t_arrival + max(0.0, one_way) / 1000.0
            lost = self._rng.random() * 100.0 < self.loss_percent
            if self.protocol == "tcp":
                if lost:                      # retransmitted after one RTO
                    due += self.tcp_rto_ms / 1000.0
                due = max(due, self._last_due[direction])   # in-order delivery
                self._last_due[direction] = due
            elif lost:
                self.dropped[direction] += 1
                return
            heap = self._out if direction == "out" else self._in
            heapq.heappush(heap, (due, next(self._n), msg))

    def _run(self) -> None:
        while not self._closed.is_set():
            now = time.perf_counter()
            for msg in self.link.poll():
                self._schedule("in", msg, now)
            to_send, to_deliver = [], []
            with self._lock:
                while self._out and self._out[0][0] <= now:
                    to_send.append(heapq.heappop(self._out)[2])
                while self._in and self._in[0][0] <= now:
                    to_deliver.append(heapq.heappop(self._in)[2])
            for msg in to_send:
                self.link.send(msg)
            for msg in to_deliver:
                msg["_rx"] = time.perf_counter()     # local arrival time (for RTT / age)
                self._ready.append(msg)
            time.sleep(self.TICK_S)
