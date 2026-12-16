#!/usr/bin/env python3
"""ENME506 Project 6.2 — P5: Live Digital-Twin UI.

Single-file, standard-library implementation (Python 3.9+; Tkinter included).

Run from the repo folder (so config.yaml is found):
    python ui/twin_ui.py
    python ui/twin_ui.py --controller-host 192.168.1.20     (two laptops)

Network contract (matches controller/controller_client.py and config.yaml):
  Controller -> UI: ui_telemetry, one JSON object per UDP datagram, to
      network.ui_port (5002). Fields: seq, t_send, r, omega, theta, u, error,
      rtt_ms, sent, received, lost, mode, protocol, delay_ms, jitter_ms, loss_percent
  UI -> Controller: ui_config, one JSON object per UDP datagram, to
      network.ui_config_port (5003). Fields:
      type="ui_config", mode ("speed"/"position"), protocol ("tcp"/"udp", the
      controller<->plant link), setpoint, delay_ms, jitter_ms, loss_percent
Telemetry and ui_config are always UDP; the TCP/UDP choice in the UI only
switches the controller<->plant link.
"""
from __future__ import annotations

import argparse
import json
import math
import queue
import socket
import threading
import time
import tkinter as tk
from collections import deque
from tkinter import ttk, messagebox

APP_TITLE = "ENME506 | Remote DC Motor Digital Twin"
DEFAULTS = {
    "ui_host": "0.0.0.0",
    "ui_port": 5002,
    "controller_host": "127.0.0.1",
    "controller_port": 5003,      # controller's ui_config port (config.yaml: ui_config_port)
    "protocol": "TCP",            # controller<->plant link (config.yaml: network.protocol)
    "refresh_ms": 100,
}


def read_config(path="config.yaml"):
    """Read the small flat subset of YAML used by this project; no dependency."""
    cfg = DEFAULTS.copy()
    try:
        with open(path, "r", encoding="utf-8") as stream:
            for raw in stream:
                line = raw.split("#", 1)[0].strip()
                if not line or ":" not in line:
                    continue
                key, value = (part.strip() for part in line.split(":", 1))
                if key == "ui_config_port":
                    key = "controller_port"
                if key == "ui_host" or key not in cfg:   # the UI always binds 0.0.0.0
                    continue
                value = value.strip("\"'")
                if key.endswith("_port") or key == "refresh_ms":
                    cfg[key] = int(value)
                elif key == "protocol":
                    cfg[key] = value.upper()
                else:
                    cfg[key] = value
    except FileNotFoundError:
        pass
    return cfg


def normalize_telemetry(obj, protocol="TCP"):
    """Normalize agreed ui_telemetry fields and tolerate legacy aliases."""
    if not isinstance(obj, dict):
        raise ValueError("Telemetry must be a JSON object")
    if "omega" not in obj:
        raise ValueError("Telemetry is missing required field: omega")

    def number(key, *aliases, default=0.0):
        value = obj.get(key)
        if value is None:
            for alias in aliases:
                if obj.get(alias) is not None:
                    value = obj[alias]
                    break
        return default if value is None else float(value)

    return {
        "seq": obj.get("seq"),
        "t_send": obj.get("t_send", obj.get("timestamp")),
        "r": number("r", "setpoint"),
        "omega": number("omega"),
        "theta": number("theta"),
        "u": number("u", "voltage"),
        "error": number("error", default=math.nan),
        "rtt_ms": number("rtt_ms", "rtt", default=math.nan),
        "sent": obj.get("sent", obj.get("packets_sent")),
        "received": obj.get("received", obj.get("packets_received")),
        "lost": obj.get("lost", obj.get("packets_lost")),
        "mode": str(obj.get("mode", "speed")).lower(),
        "protocol": str(obj.get("protocol", protocol)).upper(),
        "_rx_time": time.perf_counter(),
    }


class TelemetryReceiver:
    """Threaded TCP/UDP receiver; Tk widgets are updated only by the UI thread."""
    def __init__(self, host, port, protocol, output_queue):
        self.host, self.port = host, int(port)
        self.protocol = protocol.upper()
        if self.protocol not in ("TCP", "UDP"):
            raise ValueError("Protocol must be TCP or UDP")
        self.output_queue = output_queue
        self.stop_event = threading.Event()
        self.sock = None
        self.error = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass

    def _decode(self, payload):
        try:
            data = json.loads(payload.decode("utf-8").strip())
            self.output_queue.put(("telemetry", normalize_telemetry(data, self.protocol)))
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            self.output_queue.put(("warning", f"Ignored invalid telemetry: {exc}"))

    def _run(self):
        try:
            if self.protocol == "UDP":
                self._run_udp()
            else:
                self._run_tcp()
        except OSError as exc:
            if not self.stop_event.is_set():
                self.error = str(exc)
                self.output_queue.put(("error", self.error))

    def _bind(self, kind):
        self.sock = socket.socket(socket.AF_INET, kind)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        self.sock.settimeout(0.4)

    def _run_udp(self):
        self._bind(socket.SOCK_DGRAM)
        while not self.stop_event.is_set():
            try:
                payload, _address = self.sock.recvfrom(65535)
                self._decode(payload)
            except socket.timeout:
                continue
            except OSError:
                break

    def _run_tcp(self):
        self._bind(socket.SOCK_STREAM)
        self.sock.listen(5)
        while not self.stop_event.is_set():
            try:
                conn, _address = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(0.4)
                buffer = b""
                while not self.stop_event.is_set():
                    try:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        buffer += chunk
                        while b"\n" in buffer:
                            line, buffer = buffer.split(b"\n", 1)
                            if line.strip():
                                self._decode(line)
                    except socket.timeout:
                        continue
                    except OSError:
                        break


class ConfigSender:
    """Send one ui_config datagram to the controller's ui_config_port (UDP)."""
    def __init__(self, host, port):
        self.host, self.port = host, int(port)

    def send(self, *, mode, protocol, setpoint, delay_ms, jitter_ms, loss_percent):
        message = {
            "type": "ui_config",
            "seq": int(time.time() * 1000),   # protocol.decode requires a seq field
            "t_send": time.time(),
            "mode": str(mode).lower(),              # "speed" or "position"
            "protocol": str(protocol).lower(),      # "tcp" or "udp"
            "setpoint": float(setpoint),
            "delay_ms": float(delay_ms),
            "jitter_ms": float(jitter_ms),
            "loss_percent": float(loss_percent),
        }
        payload = json.dumps(message, separators=(",", ":")).encode("utf-8")
        # UDP is connectionless: sendto() succeeds even if the controller is not
        # running. The controller prints "ui_config applied" when it gets it, and
        # the telemetry (mode / r) changes in the UI.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(payload, (self.host, self.port))
        return message


class MiniPlot(tk.Canvas):
    """Lightweight scrolling plot, avoiding non-standard plotting packages."""
    def __init__(self, master, title, unit, **kwargs):
        super().__init__(master, background="#111c2e", highlightthickness=1,
                         highlightbackground="#26364d", **kwargs)
        self.title, self.unit, self.series = title, unit, []
        self.bind("<Configure>", lambda _event: self.redraw())

    def set_series(self, series):
        self.series = series
        self.redraw()

    def redraw(self):
        self.delete("all")
        width, height = max(self.winfo_width(), 230), max(self.winfo_height(), 145)
        left, right, top, bottom = 48, width - 12, 30, height - 25
        self.create_text(12, 9, text=self.title, anchor="nw", fill="#e7eef9",
                         font=("Segoe UI", 9, "bold"))
        for index in range(5):
            y = top + index * (bottom - top) / 4
            self.create_line(left, y, right, y, fill="#26364d")
        values = [v for _name, seq, _color in self.series for v in seq if math.isfinite(v)]
        if not values:
            self.create_text((left + right) / 2, (top + bottom) / 2,
                             text="Waiting for live telemetry", fill="#91a4bd")
            return
        low, high = min(values), max(values)
        if abs(high - low) < 1e-9:
            low, high = low - 1, high + 1
        else:
            margin = (high - low) * 0.12
            low, high = low - margin, high + margin
        count = max(len(seq) for _name, seq, _color in self.series)
        for i in range(5):
            value = high - i * (high - low) / 4
            y = top + i * (bottom - top) / 4
            self.create_text(left - 6, y, text=f"{value:.2f}", anchor="e",
                             fill="#91a4bd", font=("Segoe UI", 7))
        for name, seq, color in self.series:
            if len(seq) < 2:
                continue
            offset = count - len(seq)
            points = []
            for i, value in enumerate(seq):
                if not math.isfinite(value):
                    continue
                x = left + (offset + i) * (right - left) / max(count - 1, 1)
                y = bottom - (value - low) * (bottom - top) / (high - low)
                points.extend((x, y))
            if len(points) < 4:
                continue
            self.create_line(*points, fill=color, width=2, smooth=True)
        self.create_text(right, height - 8, text=self.unit, anchor="e",
                         fill="#91a4bd", font=("Segoe UI", 7))


class DigitalTwinUI:
    def __init__(self, root, config):
        self.root, self.config = root, config
        self.root.title(APP_TITLE)
        self.root.geometry("1260x850")
        self.root.minsize(1000, 700)
        self.events = queue.Queue()
        self.receiver = None
        self.samples = deque(maxlen=240)
        self.last_rx = None
        self.closing = False
        self.vars = {
            "host": tk.StringVar(value=str(config["ui_host"])),
            "port": tk.StringVar(value=str(config["ui_port"])),
            "controller_host": tk.StringVar(value=str(config["controller_host"])),
            "controller_port": tk.StringVar(value=str(config["controller_port"])),
            "protocol": tk.StringVar(value=str(config["protocol"]).upper()),
            "mode": tk.StringVar(value="speed"),
            "setpoint": tk.DoubleVar(value=0.5),   # rad/s; motor max is about 1.2 rad/s at 12 V
            "delay": tk.DoubleVar(value=0.0),
            "jitter": tk.DoubleVar(value=0.0),
            "loss": tk.DoubleVar(value=0.0),
            "status": tk.StringVar(value="NOT CONNECTED"),
        }
        self.metric_vars = {key: tk.StringVar(value="—") for key in
                            ("omega", "theta", "u", "error", "rtt", "seq", "packets")}
        self._style()
        self._build()
        self.root.after(max(50, int(config["refresh_ms"])), self._poll)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.after(250, self.start_listener)

    def _style(self):
        self.root.configure(bg="#0b1220")
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#0b1220")
        style.configure("TLabelframe", background="#111c2e", foreground="#e7eef9")
        style.configure("TLabelframe.Label", background="#111c2e", foreground="#a9bdd5",
                        font=("Segoe UI", 9, "bold"))
        style.configure("TLabel", background="#0b1220", foreground="#e7eef9",
                        font=("Segoe UI", 9))
        style.configure("TButton", padding=7, font=("Segoe UI", 9, "bold"))
        style.configure("TEntry", fieldbackground="#17253a", foreground="#e7eef9")
        style.configure("TCombobox", fieldbackground="#17253a", foreground="#e7eef9")
        style.map("TCombobox", fieldbackground=[("readonly", "#17253a")],
                  foreground=[("readonly", "#e7eef9")],
                  selectbackground=[("readonly", "#17253a")],
                  selectforeground=[("readonly", "#e7eef9")])
        style.configure("Horizontal.TScale", background="#111c2e")

    def _build(self):
        header = ttk.Frame(self.root, padding=(16, 13))
        header.pack(fill="x")
        ttk.Label(header, text="REMOTE DC MOTOR  /  DIGITAL TWIN",
                  font=("Segoe UI", 18, "bold")).pack(side="left")
        ttk.Label(header, text="ENME506   •   PROJECT 6.2",
                  foreground="#70c7bd").pack(side="right")

        connection = ttk.LabelFrame(self.root, text="LIVE CONNECTION", padding=10)
        connection.pack(fill="x", padx=14, pady=(0, 9))
        fields = [("UI bind IP", "host", 14), ("UI port", "port", 7),
                  ("Controller IP", "controller_host", 14),
                  ("ui_config port", "controller_port", 7)]
        for col, (label, key, width) in enumerate(fields):
            ttk.Label(connection, text=label).grid(row=0, column=col * 2, padx=(3, 4), sticky="w")
            ttk.Entry(connection, textvariable=self.vars[key], width=width).grid(
                row=0, column=col * 2 + 1, padx=(0, 10), sticky="w")
        ttk.Label(connection, text="Plant link").grid(row=0, column=8, padx=(2, 4))
        ttk.Combobox(connection, textvariable=self.vars["protocol"], values=("TCP", "UDP"),
                     state="readonly", width=7).grid(row=0, column=9, padx=3)
        ttk.Button(connection, text="Restart listener", command=self.start_listener).grid(
            row=0, column=10, padx=7)
        ttk.Button(connection, text="Stop", command=self.stop_listener).grid(row=0, column=11, padx=3)
        ttk.Label(connection, textvariable=self.vars["status"], foreground="#70c7bd",
                  font=("Segoe UI", 9, "bold")).grid(row=1, column=0, columnspan=12,
                                                       sticky="w", pady=(9, 0))

        cards = ttk.Frame(self.root, padding=(11, 0))
        cards.pack(fill="x")
        metrics = [("ACTUAL SPEED  ω", "omega", "rad/s"), ("POSITION  θ", "theta", "rad"),
                   ("CONTROL INPUT  u", "u", "V"), ("TRACKING ERROR", "error", ""),
                   ("NETWORK RTT", "rtt", "ms"), ("SEQUENCE", "seq", "")]
        for col, (title, key, unit) in enumerate(metrics):
            card = tk.Frame(cards, bg="#111c2e", highlightbackground="#26364d",
                            highlightthickness=1, padx=11, pady=9)
            card.grid(row=0, column=col, sticky="nsew", padx=3, pady=5)
            cards.columnconfigure(col, weight=1)
            tk.Label(card, text=title, bg="#111c2e", fg="#91a4bd",
                     font=("Segoe UI", 8, "bold")).pack(anchor="w")
            tk.Label(card, textvariable=self.metric_vars[key], bg="#111c2e", fg="#70c7bd",
                     font=("Segoe UI", 18, "bold")).pack(anchor="w", pady=(3, 0))
            if unit:
                tk.Label(card, text=unit, bg="#111c2e", fg="#91a4bd",
                         font=("Segoe UI", 8)).pack(anchor="w")

        body = ttk.Frame(self.root, padding=(12, 3, 12, 10))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)
        plots = ttk.Frame(body)
        plots.grid(row=0, column=0, sticky="nsew", padx=(0, 9))
        plots.columnconfigure((0, 1), weight=1)
        plots.rowconfigure((0, 1), weight=1)
        self.plot_speed = MiniPlot(plots, "SPEED TRACKING  /  actual vs reference", "rad/s")
        self.plot_position = MiniPlot(plots, "POSITION  /  actual vs reference", "rad")
        self.plot_voltage = MiniPlot(plots, "CONTROL VOLTAGE", "V")
        self.plot_error = MiniPlot(plots, "TRACKING ERROR", "error")
        for widget, row, col in ((self.plot_speed, 0, 0), (self.plot_position, 0, 1),
                                 (self.plot_voltage, 1, 0), (self.plot_error, 1, 1)):
            widget.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)

        side = ttk.Frame(body)
        side.grid(row=0, column=1, sticky="nsew")
        controls = ttk.LabelFrame(side, text="CONTROL & NETWORK SETTINGS", padding=8)
        controls.pack(fill="x", pady=4)
        ttk.Label(controls, text="Control mode").pack(anchor="w")
        mode_box = ttk.Combobox(controls, textvariable=self.vars["mode"],
                                values=("speed", "position"), state="readonly")
        mode_box.pack(fill="x", pady=(3, 9))
        mode_box.bind("<<ComboboxSelected>>", lambda _e: self._mode_changed())
        self.setpoint_value = self._slider_title(controls, "Setpoint", "0.50 rad/s")
        self.setpoint_scale = ttk.Scale(controls, from_=0, to=1.2, variable=self.vars["setpoint"],
                                        command=lambda _v: self._update_control_labels())
        self.setpoint_scale.pack(fill="x", pady=(0, 3))
        self.delay_value = self._slider_title(controls, "Artificial delay (ms)", "0 ms")
        ttk.Scale(controls, from_=0, to=150, variable=self.vars["delay"],
                  command=lambda _v: self._update_control_labels()).pack(fill="x", pady=(0, 3))
        self.jitter_value = self._slider_title(controls, "Jitter (ms)", "0 ms")
        ttk.Scale(controls, from_=0, to=50, variable=self.vars["jitter"],
                  command=lambda _v: self._update_control_labels()).pack(fill="x", pady=(0, 3))
        self.loss_value = self._slider_title(controls, "Packet loss (%)", "0.0 %")
        ttk.Scale(controls, from_=0, to=30, variable=self.vars["loss"],
                  command=lambda _v: self._update_control_labels()).pack(fill="x", pady=(0, 6))
        ttk.Button(controls, text="APPLY SETTINGS  /  SEND ui_config",
                   command=self.apply_settings).pack(fill="x")

        network = ttk.LabelFrame(side, text="PACKET STATISTICS", padding=10)
        network.pack(fill="x", pady=4)
        ttk.Label(network, text="Sent / Received / Lost").grid(row=0, column=0, sticky="w")
        self.packets_label = ttk.Label(network, textvariable=self.metric_vars["packets"],
                                       font=("Segoe UI", 11, "bold"), foreground="#70c7bd")
        self.packets_label.grid(row=0, column=1, sticky="e", padx=6)
        network.columnconfigure(1, weight=1)

        motor = ttk.LabelFrame(side, text="MOTOR SHAFT — LIVE POSITION", padding=10)
        motor.pack(fill="both", expand=True, pady=4)
        self.shaft = tk.Canvas(motor, height=110, bg="#111c2e", highlightthickness=0)
        self.shaft.pack(fill="both", expand=True)
        self.shaft.bind("<Configure>", lambda _event: self._draw_shaft())
        self.theta = 0.0
        self._draw_shaft()

        ttk.Label(self.root,
                  text="ui_telemetry: UDP datagrams in (port 5002)     •     ui_config: UDP datagram out (port 5003)",
                  foreground="#91a4bd", padding=(14, 5)).pack(fill="x")

    @staticmethod
    def _slider_title(parent, text, value):
        """One row: the slider's name on the left, its value (returned) on the right."""
        row = ttk.Frame(parent)
        row.pack(fill="x")
        ttk.Label(row, text=text).pack(side="left")
        label = ttk.Label(row, text=value)
        label.pack(side="right")
        return label

    def _update_control_labels(self):
        self.setpoint_value.configure(text=f"{self.vars['setpoint'].get():.2f}")
        unit = "rad/s" if self.vars["mode"].get() == "speed" else "rad"
        self.setpoint_value.configure(text=f"{self.vars['setpoint'].get():.2f} {unit}")
        self.delay_value.configure(text=f"{self.vars['delay'].get():.0f} ms")
        self.jitter_value.configure(text=f"{self.vars['jitter'].get():.0f} ms")
        self.loss_value.configure(text=f"{self.vars['loss'].get():.1f} %")

    def _mode_changed(self):
        # Speed: 0-1.2 rad/s (about the 12 V limit). Position: 0-2*pi rad.
        if self.vars["mode"].get() == "speed":
            self.setpoint_scale.configure(to=1.2)
            self.vars["setpoint"].set(min(self.vars["setpoint"].get(), 1.2))
        else:
            self.setpoint_scale.configure(to=6.28)
        self._update_control_labels()

    def start_listener(self):
        self.stop_listener(update_status=False)
        try:
            port = int(self.vars["port"].get())
            if not 1 <= port <= 65535:
                raise ValueError
            protocol = "UDP"    # the controller always sends ui_telemetry over UDP
            self.receiver = TelemetryReceiver(self.vars["host"].get().strip(), port,
                                              protocol, self.events)
            self.receiver.start()
            self.vars["status"].set(f"LISTENING  •  {protocol}  •  {self.vars['host'].get()}:{port}")
        except (ValueError, OSError) as exc:
            self.vars["status"].set(f"Connection setup failed: {exc}")
            messagebox.showerror("Listener setup", str(exc))

    def stop_listener(self, update_status=True):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
        if update_status:
            self.vars["status"].set("LISTENER STOPPED")

    def apply_settings(self):
        print("[ui] Apply pressed", flush=True)
        try:
            port = int(self.vars["controller_port"].get())
            if not 1 <= port <= 65535:
                raise ValueError("Controller config port must be 1–65535")
            protocol = self.vars["protocol"].get().upper()
            if protocol not in ("TCP", "UDP"):
                raise ValueError("Choose TCP or UDP")
            sender = ConfigSender(self.vars["controller_host"].get().strip(), port)
            settings = dict(mode=self.vars["mode"].get(), protocol=protocol,
                            setpoint=self.vars["setpoint"].get(),
                            delay_ms=self.vars["delay"].get(),
                            jitter_ms=self.vars["jitter"].get(),
                            loss_percent=self.vars["loss"].get())
        except ValueError as exc:
            print(f"[ui] ui_config not sent: {exc}", flush=True)
            self.vars["status"].set(f"ui_config not sent: {exc}")
            return
        self.vars["status"].set("Sending ui_config ...")
        # The network part runs in a background thread, so the window never freezes
        # even when the controller is not running. The result comes back through
        # self.events and is shown in the status line by _poll().
        threading.Thread(target=self._send_config_worker, args=(sender, settings),
                         daemon=True).start()

    def _send_config_worker(self, sender, settings):
        try:
            message = sender.send(**settings)
            print(f"[ui] ui_config sent to {sender.host}:{sender.port}: {message}", flush=True)
            self.events.put(("info", f"ui_config sent  •  {message['mode']}  •  link {message['protocol']}"
                                     f"  •  {message['delay_ms']:.0f} ms"))
        except Exception as exc:   # show any failure instead of dying silently
            print(f"[ui] ui_config FAILED: {exc!r}", flush=True)
            self.events.put(("warning", f"ui_config not sent (controller unavailable): {exc}"))

    def _poll(self):
        if self.closing:
            return
        changed = False
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "telemetry":
                self.samples.append(payload)
                self.last_rx = time.perf_counter()
                self._update_metrics(payload)
                self.theta = payload["theta"]
                changed = True
            elif kind == "error":
                self.vars["status"].set(f"SOCKET ERROR: {payload}")
            elif kind in ("warning", "info"):
                self.vars["status"].set(payload)
                self.status_hold_until = time.perf_counter() + 5.0
        if (self.receiver and self.last_rx is not None
                and time.perf_counter() >= getattr(self, "status_hold_until", 0.0)):
            age = time.perf_counter() - self.last_rx
            if age < 1.0:
                self.vars["status"].set(f"LIVE  •  {self.receiver.protocol}  •  data age {age*1000:.0f} ms")
            else:
                self.vars["status"].set(f"WAITING FOR DATA  •  last update {age:.1f} s ago")
        if changed:
            self._refresh_plots()
            self._draw_shaft()
        self.root.after(max(50, int(self.config["refresh_ms"])), self._poll)

    def _update_metrics(self, sample):
        def fmt(value, digits=3):
            return "—" if value is None or (isinstance(value, float) and math.isnan(value)) else f"{value:.{digits}f}"
        self.metric_vars["omega"].set(fmt(sample["omega"]))
        self.metric_vars["theta"].set(fmt(sample["theta"]))
        self.metric_vars["u"].set(fmt(sample["u"]))
        error = sample["error"]
        if math.isnan(error):
            error = sample["r"] - sample["omega"]
        self.metric_vars["error"].set(fmt(error))
        self.metric_vars["rtt"].set(fmt(sample["rtt_ms"], 2))
        self.metric_vars["seq"].set("—" if sample["seq"] is None else str(sample["seq"]))
        sent, received, lost = sample["sent"], sample["received"], sample["lost"]
        self.metric_vars["packets"].set(
            f"{sent if sent is not None else '—'} / {received if received is not None else '—'} / {lost if lost is not None else '—'}")

    def _refresh_plots(self):
        data = list(self.samples)
        speed = [x["omega"] for x in data]
        # The setpoint belongs to the controlled variable; NaN leaves the other plot without it.
        speed_ref = [x["r"] if x["mode"] == "speed" else math.nan for x in data]
        position_ref = [x["r"] if x["mode"] == "position" else math.nan for x in data]
        position = [x["theta"] for x in data]
        voltage = [x["u"] for x in data]
        errors = [x["error"] if math.isfinite(x["error"]) else x["r"] - x["omega"] for x in data]
        self.plot_speed.set_series([("Actual", speed, "#45a7ff"), ("Reference", speed_ref, "#ff8b72")])
        self.plot_position.set_series([("Position", position, "#55d6be"),
                                       ("Reference", position_ref, "#ff8b72")])
        self.plot_voltage.set_series([("Voltage", voltage, "#b69cff")])
        self.plot_error.set_series([("Error", errors, "#ffbd69")])

    def _draw_shaft(self):
        canvas = self.shaft
        canvas.delete("all")
        w, h = max(canvas.winfo_width(), 180), max(canvas.winfo_height(), 80)
        cx, cy = w / 2, (h - 20) / 2
        radius = min(w, h - 20) * 0.45
        canvas.create_oval(cx-radius, cy-radius, cx+radius, cy+radius,
                           outline="#526783", width=5)
        canvas.create_oval(cx-radius*.72, cy-radius*.72, cx+radius*.72, cy+radius*.72,
                           outline="#263f5e", width=2)
        angle = self.theta
        ex, ey = cx + radius*.88*math.cos(angle), cy - radius*.88*math.sin(angle)
        canvas.create_line(cx, cy, ex, ey, fill="#70c7bd", width=5, arrow=tk.LAST)
        canvas.create_oval(cx-7, cy-7, cx+7, cy+7, fill="#e7eef9", outline="")
        canvas.create_text(cx, h-13, text=f"θ = {self.theta:.3f} rad",
                           fill="#91a4bd", font=("Segoe UI", 9, "bold"))

    def _close(self):
        self.closing = True
        self.stop_listener(update_status=False)
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description="ENME506 Project 6.2 live digital-twin UI")
    parser.add_argument("--host", default=None, help="UI bind IP (default: config.yaml or 0.0.0.0)")
    parser.add_argument("--port", type=int, default=None, help="UI telemetry port")
    parser.add_argument("--controller-host", default=None,
                        help="Controller IP for ui_config (default 127.0.0.1)")
    args = parser.parse_args()
    cfg = read_config()
    if args.host is not None:
        cfg["ui_host"] = args.host
    if args.port is not None:
        cfg["ui_port"] = args.port
    if args.controller_host is not None:
        cfg["controller_host"] = args.controller_host
    root = tk.Tk()
    DigitalTwinUI(root, cfg)
    root.mainloop()


if __name__ == "__main__":
    main()