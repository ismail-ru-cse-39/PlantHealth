from __future__ import annotations

import csv
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import LEAF_INTERVAL_SECONDS, MOISTURE_POLL_SECONDS, data_dir
from .data_layout import ensure_layout, load_calibration, raw_to_percent
from .decide import StateEngine
from .leaf_model import load_leaf_model, predict_leaf
from .moisture_model import load_moisture_model, predict_moisture
from .mqtt_link import MQTTTopics, open_mqtt_link
from .sensors import SensorError, capture_image, read_joystick, show_led

LOG_FIELDS = (
    "timestamp",
    "leaf_class",
    "leaf_probability",
    "moisture_raw",
    "moisture_pct",
    "moisture_class",
    "state",
    "state_reason",
    "quality_flags",
    "buffered",
)


def retain_leaf(previous, previous_at: float, now: float, failed: bool, stale_after: float):
    """Keep a leaf result that is still inside the freshness window when the camera fails."""
    if not failed:
        return previous, previous_at
    if previous is not None and now - previous_at <= stale_after:
        return previous, previous_at
    return None, previous_at


def fresh_moisture(payload: dict | None, calibration, previous_percent: float | None):
    """A replayed message keeps its time and is never a fresh moisture reading."""
    if not payload or payload.get("moisture_raw") is None:
        return None, None, None, None, None, False
    raw = float(payload["moisture_raw"])
    percent = raw_to_percent(raw, calibration) if calibration else payload.get("moisture_pct")
    if percent is not None:
        percent = float(percent)
    temp = payload.get("air_temp_c")
    humid = payload.get("air_humidity_pct")
    delta = payload.get("delta")
    if delta is None and percent is not None and previous_percent is not None:
        delta = percent - previous_percent
    fresh = not bool(payload.get("buffered")) and payload.get("timestamp") is not None
    timestamp = float(payload["timestamp"]) if fresh else None
    return raw, percent, None if delta is None else float(delta), temp, humid, timestamp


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
        writer.writerow({key: "" if row.get(key) is None else row.get(key) for key in LOG_FIELDS})


def run_live(
    home: Path,
    once: bool = False,
    reader=None,
    camera=None,
    interval: int = LEAF_INTERVAL_SECONDS,
    pause=time.sleep,
    link=None,
    serve_dashboard: bool = False,
    joystick=None,
    engine: StateEngine | None = None,
) -> None:
    """Pi B, or a local check when a reader is passed in. Pi B decides. The photograph stays here."""
    ensure_layout(home)
    use_local_probe = reader is not None
    if not use_local_probe:
        reader = None
    camera = camera or capture_image
    joystick = joystick if joystick is not None else read_joystick
    model, threshold = load_leaf_model(home)
    moisture_model = load_moisture_model(home)
    calibration = load_calibration(home)
    engine = engine or StateEngine()
    if serve_dashboard:
        _start_dashboard(home, engine)
    link = link if link is not None or use_local_probe else open_mqtt_link("pi-b")
    inbox: dict[str, dict] = {}
    if link is not None and not use_local_probe:
        link.subscribe(MQTTTopics.features, lambda _topic, payload, _qos: inbox.__setitem__("features", payload))
        link.subscribe(MQTTTopics.status_a, lambda _topic, payload, _qos: inbox.__setitem__("status", payload))
    previous = _last_percent(home)
    last_leaf = None
    last_leaf_at = 0.0
    last_moisture_class = None
    previous_state = engine.current
    while True:
        now = time.time()
        pressed = joystick() if joystick else None
        if pressed:
            engine.set_override(pressed, now=now)
        raw = percent = moisture_class = moisture_timestamp = None
        temp = humid = None
        flags = ""
        buffered = False
        if use_local_probe:
            try:
                reading = reader()
                raw = reading.raw
                temp = reading.air_temp_c
                humid = reading.air_humidity_pct
                percent = raw_to_percent(raw, calibration) if calibration else None
                from .sense import reading_flags

                flags = ";".join(reading_flags(raw, temp, humid, percent))
                if percent is not None:
                    delta = 0.0 if previous is None else percent - previous
                    previous = percent
                    moisture_class, _ = predict_moisture(moisture_model, percent, delta, temp, humid)
                    moisture_timestamp = now
            except SensorError:
                from .sense import reading_flags

                flags = ";".join(reading_flags(None, None, None, None))
        else:
            view = fresh_moisture(inbox.get("features"), calibration, previous)
            raw, percent, delta, temp, humid, moisture_timestamp = view
            buffered = bool(inbox.get("features", {}).get("buffered"))
            flags = str(inbox.get("features", {}).get("quality_flags") or "")
            if percent is not None and moisture_timestamp is not None:
                previous = percent
                moisture_class, _ = predict_moisture(
                    moisture_model,
                    percent,
                    0.0 if delta is None else delta,
                    temp,
                    humid,
                )
        need_leaf = last_leaf is None or moisture_class != last_moisture_class or (now - last_leaf_at) >= interval
        if need_leaf:
            try:
                image = camera()
                leaf_class, probability, _ = predict_leaf(model, image)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                image.convert("RGB").save(data_dir(home) / "live" / "images" / f"{stamp}.jpg", format="JPEG", quality=95)
                last_leaf = (leaf_class, probability)
                last_leaf_at = now
            except SensorError:
                last_leaf, last_leaf_at = retain_leaf(last_leaf, last_leaf_at, now, True, engine.leaf_stale_seconds)
        if last_leaf is None:
            leaf_class = probability = None
            leaf_timestamp = None
        else:
            leaf_class, probability = last_leaf
            leaf_timestamp = last_leaf_at
        state = engine.evaluate(
            moisture_class,
            moisture_timestamp,
            leaf_class,
            probability,
            leaf_timestamp,
            threshold,
            now,
        )
        if state.label != previous_state:
            engine.log_change(home, state)
            previous_state = state.label
        show_led(state.label)
        if link is not None and not use_local_probe:
            link.publish(MQTTTopics.status_b, {"unix_time": now, "state": state.label, "online": True}, qos=1)
        moisture_text = "unknown" if percent is None else f"{moisture_class or 'unknown'}, {percent:.0f}%"
        leaf_text = "unknown" if leaf_class is None else f"{leaf_class} ({probability:.2f})"
        print(f"{state.label}\nReason: {state.reason}\nLeaf: {leaf_text}\nMoisture: {moisture_text}", flush=True)
        print(flush=True)
        _append_log(
            home,
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "leaf_class": leaf_class or "",
                "leaf_probability": "" if probability is None else f"{probability:.4f}",
                "moisture_raw": "" if raw is None else f"{raw:.4f}",
                "moisture_pct": "" if percent is None else f"{percent:.4f}",
                "moisture_class": moisture_class or "",
                "state": state.label,
                "state_reason": state.reason,
                "quality_flags": flags,
                "buffered": str(buffered).lower(),
            },
        )
        last_moisture_class = moisture_class
        if once:
            return
        pause(MOISTURE_POLL_SECONDS)


def run_decide(home: Path, once: bool = False, camera=None, link=None, pause=time.sleep) -> None:
    """Pi B. Subscribe to Pi A, read the local camera, and publish the plant state."""
    run_live(
        home,
        once=once,
        reader=None,
        camera=camera,
        pause=pause,
        link=link if link is not None else open_mqtt_link("pi-b"),
        serve_dashboard=True,
    )


def _start_dashboard(home: Path, engine: StateEngine) -> None:
    from .dashboard import create_app

    app = create_app(home, engine)

    def serve():
        app.run(host="127.0.0.1", port=5000, use_reloader=False, threaded=True)

    threading.Thread(target=serve, daemon=True).start()
