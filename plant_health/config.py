from __future__ import annotations

import os
from pathlib import Path

LEAF_CLASSES = ("Damaged", "Healthy", "Wilting", "Yellowing")
MOISTURE_CLASSES = ("Dry", "Adequate", "Wet")
IMAGE_SIZE = 224
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
SEED = 42
LEAF_INTERVAL_SECONDS = 600
MOISTURE_POLL_SECONDS = 5
HEALTHY_THRESHOLD_DEFAULT = 0.60
CSV_FIELDS = (
    "id",
    "timestamp",
    "image",
    "moisture_raw",
    "moisture_pct",
    "air_temp_c",
    "air_humidity_pct",
    "leaf_label",
    "moisture_label",
    "device_id",
    "session_id",
    "source",
    "quality_flags",
    "moisture_raw_unit",
    "moisture_pct_unit",
    "air_temp_unit",
    "air_humidity_unit",
)


def project_home() -> Path:
    override = os.environ.get("PLANT_HEALTH_HOME")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[1]


def data_dir(home: Path | None = None) -> Path:
    return (home or project_home()) / "data"


def model_dir(home: Path | None = None) -> Path:
    return (home or project_home()) / "models"
