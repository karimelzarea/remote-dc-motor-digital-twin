"""
ENME506 Project 6.2 — P5 Digital Twin UI
Run: python p5_digital_twin_ui.py
Optional config.yaml (PyYAML is not required; simple key:value settings are read).
Telemetry: newline-delimited JSON sent by the controller to this UI's TCP port.
Expected telemetry fields: seq, t_send, r, omega, theta, u, error, rtt_ms,
                           sent, received, lost
UI config fields: mode, protocol, setpoint, delay, loss
"""

import csv
import json
import math
import queue
import socket
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_TITLE = "ENME506 | Remote DC Motor Digital Twin"
DEFAULTS = {
    "ui_host": "0.0.0.0",
    "ui_port": 5002,
    "controller_host": "127.0.0.1",
    "controller_port": 5001,
    "refresh_ms": 100,
    "demo_mode": True,
}

def read_simple_config(path="config.yaml"):
    cfg = DEFAULTS.copy()
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.split("#", 1)[0].strip()
                if not line or ":" not in line:
                    continue
                key, value = [x.strip() for x in line.split(":", 1)]
                if key in cfg:
                    if value.lower() in ("true", "false"):
                        cfg[key] = value.lower() == "true"
                    else:
                        try:
                            cfg[key] = int(value)
                        except ValueError:
                            cfg[key] = value.strip("\"'")
    except FileNotFoundError:
        pass
    return cfg

class DigitalTwinUI:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1120x760")
        self.root.minsize(900, 650)

        self.cfg = read_simple_config()
        self.events = queue.Queue()
        self.running = True
        self.telemetry_socket = None
        self.server_socket = None
        self.csv_rows = []
        self.csv_index = 0
        self.demo_time = 0.0
        self.theta = 0.0
        self.last_update = time.time()
        self.packet = {"seq": 0, "r": 1.0, "omega": 0.0, "theta": 0.0,
                       "u": 0.0, "error": 1.0, "rtt_ms": 0.0,
                       "sent": 0, "received": 0, "lost": 0}
        self.mode = tk.StringVar(value="speed")
        self.protocol = tk.StringVar(value="TCP")
        self.setpoint = tk.DoubleVar(value=1.0)   # rad/s (motor max is about 1.2 rad/s at 12 V)
        self.delay = tk.DoubleVar(value=0.0)
        self.loss = tk.DoubleVar(value=0.0)
        self.status = tk.StringVar(value="DEMO MODE — waiting for live telemetry")
        self.source = tk.StringVar(value="Demo")
        self._build_ui()
        self._start_listener()
        self._tick()

    def _build_ui(self):
        self.root.configure(bg="#101827")
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#101827")
        style.configure("Card.TFrame", background="#1b293b")
        style.configure("TLabel", background="#1b293b", foreground="#e8eef7",
                        font=("Arial", 10))
        style.configure("Title.TLabel", background="#101827", foreground="#ffffff",
                        font=("Arial", 20, "bold"))
        style.configure("Value.TLabel", background="#1b293b", foreground="#55d6be",
                        font=("Arial", 19, "bold"))
        style.configure("TButton", font=("Arial", 10, "bold"), padding=6)
        style.configure("TScale", background="#1b293b")

        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 12))
        ttk.Label(header, text="REMOTE DC MOTOR | DIGITAL TWIN", style="Title.TLabel").pack(side="left")
        ttk.Label(header, textvariable=self.status, background="#101827",
                  foreground="#55d6be").pack(side="right")

        metrics = ttk.Frame(outer)
        metrics.pack(fill="x", pady=(0, 12))
        self.metric_labels = {}
        metric_defs = [("Setpoint", "r", "rad/s"), ("Actual Speed", "omega", "rad/s"),
                       ("Position", "theta", "rad"), ("Voltage", "u", "V"),
                       ("Error", "error", "rad/s"), ("RTT", "rtt_ms", "ms")]
        for title, key, unit in metric_defs:
            card = ttk.Frame(metrics, style="Card.TFrame", padding=12)
            card.pack(side="left", fill="both", expand=True, padx=4)
            ttk.Label(card, text=title).pack(anchor="w")
            val = ttk.Label(card, text="0.0", style="Value.TLabel")
            val.pack(anchor="w", pady=(6, 0))
            ttk.Label(card, text=unit).pack(anchor="w")
            self.metric_labels[key] = val

        middle = ttk.Frame(outer)
        middle.pack(fill="both", expand=True)
        left = ttk.Frame(middle, style="Card.TFrame", padding=14)
        left.pack(side="left", fill="y", padx=(0, 8))
        right = ttk.Frame(middle, style="Card.TFrame", padding=12)
        right.pack(side="left", fill="both", expand=True)

        ttk.Label(left, text="CONTROL PANEL", font=("Arial", 13, "bold")).pack(anchor="w", pady=(0, 10))
        ttk.Label(left, text="Operating mode").pack(anchor="w")
        mode_box = ttk.Combobox(left, textvariable=self.mode, values=["speed", "pos"],
                                state="readonly", width=22)
        mode_box.pack(fill="x", pady=(3, 10))
        mode_box.bind("<<ComboboxSelected>>", lambda e: self._send_config())

        ttk.Label(left, text="Communication protocol").pack(anchor="w")
        protocol_box = ttk.Combobox(left, textvariable=self.protocol, values=["TCP", "UDP"],
                                    state="readonly", width=22)
        protocol_box.pack(fill="x", pady=(3, 10))
        protocol_box.bind("<<ComboboxSelected>>", lambda e: self._send_config())

        ttk.Label(left, text="Setpoint (rad/s or rad)").pack(anchor="w")
        self.setpoint_scale = ttk.Scale(left, from_=0, to=1.2, variable=self.setpoint,
                                        command=lambda v: self._update_labels())
        self.setpoint_scale.bind("<ButtonRelease-1>", lambda e: self._send_config())
        self.setpoint_scale.pack(fill="x", pady=(3, 2))
        self.setpoint_value = ttk.Label(left, text="1.00")
        self.setpoint_value.pack(anchor="e", pady=(0, 10))

        ttk.Label(left, text="Network delay (ms)").pack(anchor="w")
        delay_scale = ttk.Scale(left, from_=0, to=150, variable=self.delay,
                                command=lambda v: self._update_labels())
        delay_scale.pack(fill="x", pady=(3, 2))
        delay_scale.bind("<ButtonRelease-1>", lambda e: self._send_config())
        self.delay_value = ttk.Label(left, text="0 ms")
        self.delay_value.pack(anchor="e", pady=(0, 10))

        ttk.Label(left, text="Packet loss (%)").pack(anchor="w")
        loss_scale = ttk.Scale(left, from_=0, to=30, variable=self.loss,
                               command=lambda v: self._update_labels())
        loss_scale.pack(fill="x", pady=(3, 2))
        loss_scale.bind("<ButtonRelease-1>", lambda e: self._send_config())
        self.loss_value = ttk.Label(left, text="0 %")
        self.loss_value.pack(anchor="e", pady=(0, 12))

        buttons = ttk.Frame(left, style="Card.TFrame")
        buttons.pack(fill="x", pady=4)
        ttk.Button(buttons, text="Load CSV Playback", command=self._load_csv).pack(fill="x", pady=3)
        ttk.Button(buttons, text="Use Demo Mode", command=self._use_demo).pack(fill="x", pady=3)
        ttk.Button(buttons, text="Send UI Config", command=self._send_config).pack(fill="x", pady=3)

        ttk.Label(left, text="PACKET COUNTERS", font=("Arial", 12, "bold")).pack(anchor="w", pady=(14, 6))
        self.counter_labels = {}
        for key in ("sent", "received", "lost", "seq"):
            row = ttk.Frame(left, style="Card.TFrame")
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=key.capitalize()).pack(side="left")
            val = ttk.Label(row, text="0", foreground="#55d6be")
            val.pack(side="right")
            self.counter_labels[key] = val

        ttk.Label(right, text="MOTOR SHAFT ANIMATION", font=("Arial", 13, "bold")).pack(anchor="w")
        self.motor_canvas = tk.Canvas(right, height=205, bg="#101827", highlightthickness=0)
        self.motor_canvas.pack(fill="x", pady=(8, 12))
        ttk.Label(right, text="LIVE SPEED TRACE", font=("Arial", 13, "bold")).pack(anchor="w")
        self.chart = tk.Canvas(right, height=230, bg="#101827", highlightthickness=0)
        self.chart.pack(fill="both", expand=True, pady=(8, 0))
        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(10, 0))
        ttk.Label(footer, text="Data source:").pack(side="left")
        ttk.Label(footer, textvariable=self.source, foreground="#55d6be",
                  background="#101827").pack(side="left", padx=5)
        ttk.Label(footer, text=f"Telemetry TCP listener: {self.cfg['ui_host']}:{self.cfg['ui_port']}",
                  background="#101827", foreground="#aab7c8").pack(side="right")

    def _start_listener(self):
        def listener():
            try:
                server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind((str(self.cfg["ui_host"]), int(self.cfg["ui_port"])))
                server.listen(3)
                server.settimeout(1.0)
                self.server_socket = server
                while self.running:
                    try:
                        conn, _addr = server.accept()
                    except socket.timeout:
                        continue
                    threading.Thread(target=self._read_client, args=(conn,), daemon=True).start()
            except OSError as exc:
                self.events.put(("status", f"Listener error: {exc}"))
        threading.Thread(target=listener, daemon=True).start()

    def _read_client(self, conn):
        buffer = b""
        try:
            with conn:
                while self.running:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buffer += chunk
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        try:
                            msg = json.loads(line.decode("utf-8"))
                            self.events.put(("telemetry", msg))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            self.events.put(("status", "Ignored malformed telemetry line"))
        except OSError:
            pass

    def _update_labels(self):
        """Called while a slider is dragged: only updates the numbers shown, sends nothing."""
        self.setpoint_value.configure(text=f"{self.setpoint.get():.2f}")
        self.delay_value.configure(text=f"{self.delay.get():.0f} ms")
        self.loss_value.configure(text=f"{self.loss.get():.1f} %")

    def _send_config(self):
        """Send ui_config once (slider released, dropdown changed or button pressed).
        The network part runs in a background thread so the window never freezes."""
        msg = {
            "type": "ui_config",
            "mode": self.mode.get(),
            "protocol": self.protocol.get(),
            "setpoint": round(self.setpoint.get(), 2),
            "delay": round(self.delay.get(), 2),
            "loss": round(self.loss.get(), 2),
        }
        self._update_labels()
        threading.Thread(target=self._send_config_worker, args=(msg,), daemon=True).start()

    def _send_config_worker(self, msg):
        try:
            with socket.create_connection(
                (str(self.cfg["controller_host"]), int(self.cfg["controller_port"])),
                timeout=0.35
            ) as sock:
                sock.sendall((json.dumps(msg) + "\n").encode("utf-8"))
            self.events.put(("status", "UI config sent"))
        except OSError:
            self.events.put(("status", "Config not sent — controller unavailable (demo still works)"))

    def _load_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, newline="", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                rows = list(reader)
            if not rows:
                raise ValueError("CSV file is empty")
            self.csv_rows = rows
            self.csv_index = 0
            self.source.set("CSV Playback")
            self.status.set(f"Loaded {len(rows)} CSV rows")
        except Exception as exc:
            messagebox.showerror("CSV error", str(exc))

    def _use_demo(self):
        self.csv_rows = []
        self.source.set("Demo")
        self.status.set("DEMO MODE — simulated motor telemetry")

    def _demo_packet(self):
        self.demo_time += 0.1
        target = self.setpoint.get()
        # Simple illustrative response for UI testing only (not the validated plant model).
        speed = target * (1.0 - math.exp(-self.demo_time / 1.2))
        speed += 0.02 * math.sin(self.demo_time * 2.0)
        if self.mode.get() == "pos":
            speed = min(target, max(0.0, target * (1.0 - math.exp(-self.demo_time / 1.8))))
        self.theta += speed * 0.1          # rad/s x 0.1 s = rad
        return {
            "seq": self.packet["seq"] + 1, "t_send": time.time(),
            "r": target, "omega": speed, "theta": self.theta,
            "u": min(12.0, max(-12.0, (target - speed) * 10.0)),
            "error": target - speed, "rtt_ms": 2.0 + abs(math.sin(self.demo_time)) * 3.0,
            "sent": self.packet["sent"] + 1, "received": self.packet["received"] + 1,
            "lost": self.packet["lost"]
        }

    def _csv_packet(self):
        row = self.csv_rows[self.csv_index]
        self.csv_index = (self.csv_index + 1) % len(self.csv_rows)
        out = {}
        for key in ("seq", "r", "omega", "theta", "u", "error", "rtt_ms", "sent", "received", "lost"):
            if key in row and row[key] != "":
                try:
                    out[key] = float(row[key])
                except ValueError:
                    pass
        return out

    def _apply_packet(self, msg):
        for key in ("seq", "r", "omega", "theta", "u", "error", "rtt_ms", "sent", "received", "lost"):
            if key in msg:
                try:
                    self.packet[key] = float(msg[key])
                except (TypeError, ValueError):
                    pass
        self.source.set("Live telemetry" if not self.csv_rows else "CSV Playback")
        self.status.set("LIVE TELEMETRY RECEIVED" if not self.csv_rows else "CSV PLAYBACK")
        self._refresh_values()

    def _refresh_values(self):
        units = {"r": ".2f", "omega": ".3f", "theta": ".2f", "u": ".2f",
                 "error": ".3f", "rtt_ms": ".1f"}
        for key, label in self.metric_labels.items():
            label.configure(text=format(self.packet.get(key, 0), units[key]))
        for key, label in self.counter_labels.items():
            label.configure(text=str(int(self.packet.get(key, 0))))

    def _draw_motor(self):
        c = self.motor_canvas
        c.delete("all")
        w = max(c.winfo_width(), 400)
        cx, cy = w // 2, 100
        c.create_rectangle(cx-130, cy-42, cx+90, cy+42, outline="#55d6be", width=3)
        c.create_text(cx-20, cy, text="DC MOTOR", fill="#e8eef7", font=("Arial", 13, "bold"))
        c.create_line(cx+90, cy, cx+160, cy, fill="#d5dfeb", width=8)
        c.create_oval(cx+145, cy-28, cx+201, cy+28, outline="#d5dfeb", width=3)
        angle = self.packet.get("theta", 0.0)
        radius = 24
        x2 = cx+173 + radius * math.cos(angle)
        y2 = cy + radius * math.sin(angle)
        c.create_line(cx+173, cy, x2, y2, fill="#ffbd69", width=4)
        c.create_text(cx, 165, text=f"Angular position: {angle:.2f} rad",
                      fill="#aab7c8", font=("Arial", 10))

    def _draw_chart(self):
        c = self.chart
        c.delete("all")
        w, h = max(c.winfo_width(), 400), max(c.winfo_height(), 180)
        left, top, right, bottom = 48, 15, w-15, h-30
        c.create_rectangle(left, top, right, bottom, outline="#52647a")
        for i in range(1, 5):
            y = top + (bottom-top)*i/5
            c.create_line(left, y, right, y, fill="#26384d")
        c.create_text(8, top+5, text="rad/s", fill="#aab7c8", anchor="w")
        hist = getattr(self, "speed_history", [])
        if len(hist) > 1:
            maxv = max(0.1, max(hist + [self.setpoint.get()]) * 1.15)   # auto-scale to the data
            points = []
            for i, v in enumerate(hist[-100:]):
                x = left + (right-left) * i / max(1, min(len(hist), 100)-1)
                y = bottom - (bottom-top) * min(max(v, 0), maxv) / maxv
                points.extend([x, y])
            if len(points) >= 4:
                c.create_line(*points, fill="#55d6be", width=2, smooth=True)
            sy = bottom - (bottom-top) * min(self.setpoint.get(), maxv) / maxv
            c.create_line(left, sy, right, sy, fill="#ffbd69", dash=(5, 3), width=2)
        c.create_text(right-4, top+8, text="Actual speed", fill="#55d6be", anchor="ne")
        c.create_text(right-4, top+24, text="Setpoint", fill="#ffbd69", anchor="ne")

    def _tick(self):
        if not self.running:
            return
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "telemetry":
                    self._apply_packet(data)
                elif kind == "status":
                    self.status.set(data)
        except queue.Empty:
            pass

        if self.csv_rows:
            self._apply_packet(self._csv_packet())
        elif self.source.get() == "Demo":
            self._apply_packet(self._demo_packet())

        hist = getattr(self, "speed_history", [])
        hist.append(float(self.packet.get("omega", 0)))
        self.speed_history = hist[-100:]
        self._draw_motor()
        self._draw_chart()
        self._refresh_values()
        self.root.after(int(self.cfg["refresh_ms"]), self._tick)

    def close(self):
        self.running = False
        try:
            if self.server_socket:
                self.server_socket.close()
        except OSError:
            pass
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = DigitalTwinUI(root)
    root.protocol("WM_DELETE_WINDOW", app.close)
    root.mainloop()
