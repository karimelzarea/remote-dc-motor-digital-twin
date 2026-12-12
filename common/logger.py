"""CSV run logger (owner: P6).

One row per controller sample. Files go to logs/ (git-ignored) unless a path is given.

    with CsvLogger(["t", "omega", "u"], path="logs/test.csv") as log:
        log.write(t=0.0, omega=0.1, u=3.2)
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

from common.config import ROOT


def default_log_path(cfg: dict, tag: str = "") -> Path:
    folder = ROOT / cfg["logging"]["directory"]
    stamp = time.strftime("%Y%m%d_%H%M%S")
    name = f'{cfg["logging"]["csv_prefix"]}_{stamp}{"_" + tag if tag else ""}.csv'
    return folder / name


class CsvLogger:
    def __init__(self, fields: list[str], path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fields = fields
        self._f = open(self.path, "w", newline="", encoding="utf-8")
        self._w = csv.DictWriter(self._f, fieldnames=fields, extrasaction="ignore")
        self._w.writeheader()

    def write(self, **row) -> None:
        self._w.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in row.items()})

    def close(self) -> None:
        if not self._f.closed:
            self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
