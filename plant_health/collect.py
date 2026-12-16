from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .config import data_dir
from .data_layout import (
    append_moisture_row,
    canonical_leaf,
    canonical_moisture,
    ensure_layout,
    fill_moisture_percents,
    load_calibration,
    raw_to_percent,
    read_moisture_rows,
    refresh_calibration,
)
from .sensors import capture_image, read_moisture


def _labelled(rows: list[dict[str, str]], name: str) -> bool:
    return any((row.get("moisture_label") or "").strip().lower() == name and (row.get("moisture_raw") or "").strip() for row in rows)


def collect_sample(
    home: Path,
    leaf_label: str | None = None,
    moisture_label: str | None = None,
    image: Image.Image | None = None,
    raw: float | None = None,
    air_temp_c: float | None = None,
    air_humidity_pct: float | None = None,
) -> dict:
    if leaf_label is None and moisture_label is None:
        raise ValueError("Pass --leaf, --moisture, or both.")
    leaf = canonical_leaf(leaf_label) if leaf_label else ""
    moisture = canonical_moisture(moisture_label) if moisture_label else ""
    ensure_layout(home)
    sensor_source = ""
    if moisture and raw is None:
        reading = read_moisture()
        raw = reading.raw
        air_temp_c = reading.air_temp_c
        air_humidity_pct = reading.air_humidity_pct
        sensor_source = reading.source
    if leaf and image is None:
        image = capture_image()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    sample_id = stamp
    device_id = os.environ.get("PLANT_HEALTH_DEVICE_ID", "local")
    session_id = os.environ.get("PLANT_HEALTH_SESSION_ID", sample_id[:8])
    source = "manual"
    if sensor_source:
        source = sensor_source
    if leaf and image is not None:
        source = "PCF8591+camera" if source == "PCF8591" else "camera"
    quality_flags = []
    if raw is None:
        quality_flags.append("MISSING_MOISTURE")
    elif raw < 0 or raw > 255:
        quality_flags.append("OUT_OF_RANGE_MOISTURE")
    if air_temp_c is None:
        quality_flags.append("MISSING_TEMPERATURE")
    if air_humidity_pct is None:
        quality_flags.append("MISSING_HUMIDITY")
    relative_image = ""
    if leaf:
        folder = data_dir(home) / "leaf" / leaf
        folder.mkdir(parents=True, exist_ok=True)
        destination = folder / f"{sample_id}.jpg"
        image.convert("RGB").save(destination, format="JPEG", quality=95)
        relative_image = f"leaf/{leaf}/{sample_id}.jpg"
    percent = None
    if moisture or raw is not None:
        calibration = load_calibration(home)
        percent = raw_to_percent(raw, calibration) if raw is not None else None
        row = {
            "id": sample_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "image": relative_image,
            "moisture_raw": "" if raw is None else f"{raw:.4f}",
            "moisture_pct": "" if percent is None else f"{percent:.4f}",
            "air_temp_c": "" if air_temp_c is None else f"{air_temp_c:.4f}",
            "air_humidity_pct": "" if air_humidity_pct is None else f"{air_humidity_pct:.4f}",
            "leaf_label": leaf,
            "moisture_label": moisture,
            "device_id": device_id,
            "session_id": session_id,
            "source": source,
            "quality_flags": ";".join(quality_flags),
            "moisture_raw_unit": "PCF8591-counts",
            "moisture_pct_unit": "%",
            "air_temp_unit": "degC",
            "air_humidity_unit": "%RH",
        }
        append_moisture_row(home, row)
        if moisture in {"Dry", "Wet"}:
            rows = read_moisture_rows(home)
            calibration = refresh_calibration(home, rows)
            both = _labelled(rows, "dry") and _labelled(rows, "wet")
            if both and (calibration is None or abs(calibration["dry_raw"] - calibration["wet_raw"]) < 1e-6):
                raise ValueError(
                    "The Dry and Wet readings are the same, so the probe is not calibrated. "
                    "Collect Dry in air and Wet with the probe tip in water."
                )
            fill_moisture_percents(home)
            updated = raw_to_percent(raw, load_calibration(home))
            if updated is not None:
                percent = updated
    return {
        "id": sample_id,
        "image": relative_image,
        "leaf_label": leaf,
        "moisture_label": moisture,
        "moisture_raw": raw,
        "moisture_pct": percent,
    }
