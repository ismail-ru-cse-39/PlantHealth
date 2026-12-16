from __future__ import annotations

import csv
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import MOISTURE_POLL_SECONDS, data_dir
from .data_layout import ensure_layout, load_calibration, raw_to_percent
from .mqtt_link import MQTTTopics, open_mqtt_link
from .sensors import MoistureReading, SensorError, read_moisture, show_letter


def reading_flags(raw: float | None, temp: float | None, humid: float | None, percent: float | None) -> list[str]:
    flags = []
    if raw is None:
        flags.append("MISSING_MOISTURE")
    elif raw < 0 or raw > 255:
        flags.append("OUT_OF_RANGE_MOISTURE")
    if temp is None:
        flags.append("MISSING_TEMPERATURE")
    if humid is None:
        flags.append("MISSING_HUMIDITY")
    if percent is None:
        flags.append("MISSING_CALIBRATION")
    return flags


def _letter(percent: float | None, online: bool) -> str:
    if not online:
        return "O"
    if percent is None:
        return "?"
    if percent < 30:
        return "D"
    if percent > 70:
        return "W"
    return "A"


def _append(home: Path, row: dict) -> None:
    path = data_dir(home) / "live" / "pi_a_telemetry.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    fields = (
        "timestamp",
        "sequence",
        "moisture_raw",
        "moisture_pct",
        "air_temp_c",
        "air_humidity_pct",
        "quality_flags",
        "online",
    )
    with path.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        if new_file:
            writer.writeheader()
        writer.writerow({key: row.get(key, "") for key in fields})


def run_sense(
    home: Path,
    once: bool = False,
    reader=None,
    link=None,
    pause=time.sleep,
    clock=time.time,
) -> None:
    """Pi A. Read the probe, keep the sample if the broker is down, and publish it to Pi B."""
    ensure_layout(home)
    reader = reader or read_moisture
    link = link or open_mqtt_link("pi-a")
    calibration = load_calibration(home)
    device_id = os.environ.get("PLANT_HEALTH_DEVICE_ID", "PI-A")
    session_id = os.environ.get("PLANT_HEALTH_SESSION_ID", datetime.now(timezone.utc).strftime("%Y%m%d%H"))
    offset = {"seconds": 0.0}
    previous = None
    sequence = 0

    def on_status(_topic, payload, _qos):
        if payload.get("unix_time") is not None:
            offset["seconds"] = float(payload["unix_time"]) - clock()

    link.subscribe(MQTTTopics.status_b, on_status)
    while True:
        now = clock() + offset["seconds"]
        sequence += 1
        raw = temp = humid = percent = None
        online = True
        try:
            reading = reader()
            if not isinstance(reading, MoistureReading):
                reading = MoistureReading(raw=float(reading))
            raw = reading.raw
            temp = reading.air_temp_c
            humid = reading.air_humidity_pct
            percent = raw_to_percent(raw, calibration) if raw is not None else None
        except SensorError:
            online = False
        flags = reading_flags(raw, temp, humid, percent)
        delta = None if percent is None or previous is None else percent - previous
        if percent is not None:
            previous = percent
        payload = {
            "timestamp": now,
            "device_id": device_id,
            "session_id": session_id,
            "sequence": sequence,
            "moisture_raw": raw,
            "moisture_pct": percent,
            "delta": delta,
            "air_temp_c": temp,
            "air_humidity_pct": humid,
            "quality_flags": ";".join(flags),
        }
        if online and raw is not None:
            link.publish(MQTTTopics.raw, payload, qos=0)
            link.publish(MQTTTopics.features, payload, qos=1)
        link.publish(
            MQTTTopics.status_a,
            {"timestamp": now, "device_id": device_id, "online": online, "sequence": sequence},
            qos=1,
        )
        _append(home, {**payload, "online": str(online).lower(), "quality_flags": payload["quality_flags"]})
        show_letter(_letter(percent, online))
        print(
            f"Pi A {'online' if online else 'offline'} sequence {sequence} "
            f"moisture {'' if percent is None else f'{percent:.0f}%'} {payload['quality_flags']}",
            flush=True,
        )
        if once:
            return
        pause(MOISTURE_POLL_SECONDS)
