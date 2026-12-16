# Two-laptop end-to-end test (MS3, owner: P6)

Goal: plant on laptop A, controller (and UI) on laptop B, same Wi-Fi or a phone hotspot.
University Wi-Fi often blocks traffic between laptops; a phone hotspot is the safe choice.

## 1. Laptop A (plant)

```bash
git pull && source .venv/bin/activate
ipconfig getifaddr en0          # macOS: prints A's IP, e.g. 172.20.10.3
# Windows: ipconfig  -> "IPv4 Address"
python plant/plant_server.py
```

If the firewall asks, **allow incoming connections** for Python (ports 5010 TCP, 5001 UDP).

## 2. Laptop B (controller)

```bash
git pull && source .venv/bin/activate
python controller/controller_client.py --set network.host=172.20.10.3 --duration 10 --log logs/two_laptop_tcp.csv
python controller/controller_client.py --set network.host=172.20.10.3 --protocol udp --duration 10 --log logs/two_laptop_udp.csv
```

The UI runs on laptop B too, so `network.ui_host` stays `127.0.0.1`.

## 3. Pass criteria

| Check | Pass if |
|---|---|
| TCP run | `status=stable`, overshoot within ±1 % of the one-laptop E1 value (≈ 2.8 %) |
| UDP run | same, and `lost` small (Wi-Fi may lose a few datagrams) |
| RTT | printed `rtt_mean_ms` is the real Wi-Fi RTT (usually 3–20 ms), note it in the report |
| Live config | `python tools/send_ui_config.py --delay-ms 80` from B changes the run |
| E1 on Wi-Fi | copy both CSVs to `experiments/data/two_laptop/` and commit |

## 4. If it does not connect

1. `ping 172.20.10.3` from B. No reply → different networks or client isolation: use a hotspot.
2. Ping works but TCP fails → firewall on A. macOS: System Settings → Network → Firewall → allow Python.
3. TCP works, UDP gets no states → the UDP reply is blocked by B's firewall; allow Python on B too.
