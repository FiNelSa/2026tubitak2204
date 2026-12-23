"""Tarama mesafesi ayarı: bu uzaklıktan daha uzaktaki yüzler taranmaz.

Android uygulama Bluetooth ile SETDISTANCE gönderir (bt_server.py yazar),
ana süreç (main.py) her taramada dosyayı taze okur. Dosya yoksa varsayılan.
"""
from __future__ import annotations

import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parent / "distance.json"
DEFAULT_MAX_DISTANCE_M = 3.0
MIN_MAX_DISTANCE_M = 0.5
MAX_MAX_DISTANCE_M = 10.0


def get_max_distance_m() -> float:
    try:
        value = float(json.loads(CONFIG.read_text(encoding="utf-8"))["max_distance_m"])
    except Exception:
        return DEFAULT_MAX_DISTANCE_M
    if not MIN_MAX_DISTANCE_M <= value <= MAX_MAX_DISTANCE_M:
        return DEFAULT_MAX_DISTANCE_M
    return value


def set_max_distance_m(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError("mesafe sayı olmalı") from None
    if not MIN_MAX_DISTANCE_M <= value <= MAX_MAX_DISTANCE_M:
        raise ValueError(
            f"mesafe {MIN_MAX_DISTANCE_M}-{MAX_MAX_DISTANCE_M} m arasında olmalı")
    tmp = CONFIG.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"max_distance_m": value}), encoding="utf-8")
    tmp.replace(CONFIG)
    return value
