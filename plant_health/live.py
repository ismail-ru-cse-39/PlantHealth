from __future__ import annotations

import csv
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import LEAF_INTERVAL_SECONDS, MOISTURE_POLL_SECONDS, data_dir
from .data_layout import ensure_layout, load_calibration, raw_to_percent
from .decide import final_decision
from .leaf_model import load_leaf_model, predict_leaf
from .moisture_model import load_moisture_model, predict_moisture
from .sensors import capture_image, read_moisture

LOG_FIELDS = (
    "timestamp",
    "leaf_class",
    "leaf_probability",
    "moisture_raw",
    "moisture_pct",
    "moisture_class",
    "decision",
)


def _log_path(home: Path) -> Path:
    return data_dir(home) / "live" / "log.csv"


def _last_percent(home: Path) -> float | None:
    path = _log_path(home)
    if not path.exists():
        return None
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        return None
    text = (rows[-1].get("moisture_pct") or "").strip()
    return float(text) if text else None


def _append_log(home: Path, row: dict[str, str]) -> None:
    path = _log_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with path.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerow(row)


def run_live(home: Path, once: bool = False, reader=None, camera=None, interval: int = LEAF_INTERVAL_SECONDS, pause=time.sleep) -> None:
    ensure_layout(home)
    reader = reader or read_moisture
    camera = camera or capture_image
    model, threshold = load_leaf_model(home)
    moisture_model = load_moisture_model(home)
    calibration = load_calibration(home)
    if calibration is None:
        raise RuntimeError(
            "Moisture is not calibrated. Collect one Dry reading and one Wet reading, then run ./run.sh train."
        )
    previous = _last_percent(home)
    last_leaf = None
    last_leaf_at = 0.0
    last_moisture_class = None
    while True:
        reading = reader()
        percent = raw_to_percent(reading.raw, calibration)
        if percent is None:
            raise RuntimeError("The moisture calibration could not convert the sensor reading.")
        delta = 0.0 if previous is None else percent - previous
        previous = percent
        moisture_class, _ = predict_moisture(
            moisture_model,
            percent,
            delta,
            reading.air_temp_c or 0.0,
            reading.air_humidity_pct or 0.0,
        )
        now = time.time()
        need_leaf = last_leaf is None or moisture_class != last_moisture_class or (now - last_leaf_at) >= interval
        if need_leaf:
            image = camera()
            leaf_class, probability, _ = predict_leaf(model, image)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            image.convert("RGB").save(data_dir(home) / "live" / "images" / f"{stamp}.jpg", format="JPEG", quality=95)
            last_leaf = (leaf_class, probability)
            last_leaf_at = now
        leaf_class, probability = last_leaf
        decision = final_decision(leaf_class, probability, moisture_class, percent, threshold)
        print(decision.render(), flush=True)
        print(flush=True)
        _append_log(
            home,
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "leaf_class": decision.leaf_class,
                "leaf_probability": f"{probability:.4f}",
                "moisture_raw": f"{reading.raw:.4f}",
                "moisture_pct": f"{percent:.4f}",
                "moisture_class": moisture_class,
                "decision": decision.label,
            },
        )
        last_moisture_class = moisture_class
        if once:
            return
        pause(MOISTURE_POLL_SECONDS)
