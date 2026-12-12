"""Shared message format (owner: P3; this version written by P6 for integration).

All messages are JSON objects. TCP: one object per line (newline-delimited).
UDP: one object per datagram. Field names follow the interface agreed on Thu 10 Dec:

  cmd           controller -> plant  {type, seq, t_send, u, mode}
  state         plant -> controller  {type, seq, t_send, omega, theta, i, ack}
  ui_telemetry  controller -> UI     {type, seq, t_send, r, omega, theta, u, error,
                                      rtt_ms, sent, received, lost, mode, protocol}
  ui_config     UI -> controller     {type, seq, ...any of: mode, protocol, setpoint,
                                      delay_ms, jitter_ms, loss_percent}

Command seq starts at 1, so ack = 0 means "no command received yet".
If P3 changes this file, keep these function names so the rest of the code still works.
"""
from __future__ import annotations

import json
import time

REQUIRED = {
    "cmd": ("seq", "t_send", "u", "mode"),
    "state": ("seq", "t_send", "omega", "theta", "i", "ack"),
    "ui_telemetry": ("seq", "t_send", "r", "omega", "theta", "u", "error",
                     "rtt_ms", "sent", "received", "lost"),
    "ui_config": ("seq",),
}
UI_CONFIG_KEYS = ("mode", "protocol", "setpoint", "delay_ms", "jitter_ms", "loss_percent")


def now() -> float:
    """Sender timestamp. Only differences on the SAME machine are meaningful."""
    return time.time()


def make_cmd(seq: int, u: float, mode: str = "speed") -> dict:
    return {"type": "cmd", "seq": seq, "t_send": now(), "u": float(u), "mode": mode}


def make_state(seq: int, omega: float, theta: float, i: float, ack: int) -> dict:
    return {"type": "state", "seq": seq, "t_send": now(), "omega": float(omega),
            "theta": float(theta), "i": float(i), "ack": int(ack)}


def make_ui_telemetry(seq: int, **fields) -> dict:
    msg = {"type": "ui_telemetry", "seq": seq, "t_send": now()}
    msg.update(fields)
    return msg


def make_ui_config(seq: int, **fields) -> dict:
    bad = set(fields) - set(UI_CONFIG_KEYS)
    if bad:
        raise ValueError(f"unknown ui_config fields: {sorted(bad)}")
    msg = {"type": "ui_config", "seq": seq}
    msg.update(fields)
    return msg


def encode(msg: dict) -> bytes:
    """Dict -> bytes. TCP framing adds the newline in tcp_link."""
    return json.dumps(msg, separators=(",", ":")).encode("utf-8")


def decode(data: bytes | str) -> dict | None:
    """Bytes -> dict, or None if the data is not a valid message (bad lines are skipped)."""
    try:
        msg = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(msg, dict):
        return None
    fields = REQUIRED.get(msg.get("type"))
    if fields is None or any(f not in msg for f in fields):
        return None
    return msg
