"""Load config.yaml and apply command-line overrides (owner: P6).

    cfg = load_config()                                  # repo/config.yaml
    cfg = load_config(overrides=["network.protocol=udp"])
    cfg["network"]["tcp_port"]
"""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "config.yaml"


def _parse_value(text: str):
    """'40' -> 40, '0.5' -> 0.5, 'true' -> True, 'udp' -> 'udp' (YAML rules)."""
    return yaml.safe_load(text)


def set_dotted(cfg: dict, dotted_key: str, value) -> None:
    keys = dotted_key.split(".")
    node = cfg
    for k in keys[:-1]:
        if k not in node or not isinstance(node[k], dict):
            raise KeyError(f"unknown config section '{k}' in '{dotted_key}'")
        node = node[k]
    if keys[-1] not in node:
        raise KeyError(f"unknown config key '{dotted_key}'")
    node[keys[-1]] = value


def load_config(path: str | Path | None = None, overrides: list[str] | None = None) -> dict:
    with open(path or DEFAULT_PATH, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    for item in overrides or []:
        if "=" not in item:
            raise ValueError(f"override must look like key.sub=value, got '{item}'")
        key, text = item.split("=", 1)
        set_dotted(cfg, key.strip(), _parse_value(text.strip()))
    return cfg


def with_overrides(cfg: dict, **dotted) -> dict:
    """Copy of cfg with keyword overrides, e.g. with_overrides(cfg, **{'network.protocol': 'udp'})."""
    out = copy.deepcopy(cfg)
    for k, v in dotted.items():
        set_dotted(out, k, v)
    return out
