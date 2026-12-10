from __future__ import annotations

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
    if moisture and raw is None:
        reading = read_moisture()
        raw = reading.raw
        air_temp_c = reading.air_temp_c
        air_humidity_pct = reading.air_humidity_pct
    if leaf and image is None:
        image = capture_image()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    sample_id = stamp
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
        }
        append_moisture_row(home, row)
        if moisture in {"Dry", "Wet"}:
            refresh_calibration(home, read_moisture_rows(home))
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
