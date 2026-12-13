"""Round-trip-time tracking for the ENME506 P3 TCP transport.

The controller records a monotonic timestamp when it sends each command.
When a state message acknowledges that command (state['ack']), elapsed time
is the RTT. This avoids requiring synchronized clocks on two laptops.
"""
from __future__ import annotations

from collections import OrderedDict, deque
import time
from typing import Any


class RTTTracker:
    """Match command sequence numbers to state acknowledgements."""

    def __init__(self, history_size: int = 1000) -> None:
        self._sent_at: OrderedDict[int, float] = OrderedDict()
        self._samples: deque[float] = deque(maxlen=history_size)
        self.last_rtt_ms: float | None = None

    def record_send(self, seq: int, sent_at: float | None = None) -> None:
        if type(seq) is not int or seq < 1:
            raise ValueError("seq must be a positive integer")
        self._sent_at[seq] = time.monotonic() if sent_at is None else sent_at
        # Bound memory if acknowledgements are missing for a long time.
        while len(self._sent_at) > self._samples.maxlen:
            self._sent_at.popitem(last=False)

    def acknowledge(self, ack: int, received_at: float | None = None) -> float | None:
        if type(ack) is not int or ack < 0:
            raise ValueError("ack must be a nonnegative integer")
        sent_at = self._sent_at.pop(ack, None)
        if sent_at is None:
            return None
        now = time.monotonic() if received_at is None else received_at
        rtt_ms = max(0.0, (now - sent_at) * 1000.0)
        self.last_rtt_ms = rtt_ms
        self._samples.append(rtt_ms)
        # Older commands are superseded by this cumulative acknowledgement.
        for old_seq in list(self._sent_at):
            if old_seq < ack:
                self._sent_at.pop(old_seq, None)
        return rtt_ms

    @property
    def samples_ms(self) -> list[float]:
        return list(self._samples)

    def summary(self) -> dict[str, float | int | None]:
        values = sorted(self._samples)
        if not values:
            return {"count": 0, "mean_ms": None, "min_ms": None,
                    "max_ms": None, "p95_ms": None}
        p95_index = min(len(values) - 1, int(0.95 * (len(values) - 1)))
        return {"count": len(values), "mean_ms": sum(values) / len(values),
                "min_ms": values[0], "max_ms": values[-1],
                "p95_ms": values[p95_index]}
