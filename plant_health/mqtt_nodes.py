from __future__ import annotations

import csv
import json
import logging
import math
import os
import queue
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .config import LEAF_INTERVAL_SECONDS, MOISTURE_POLL_SECONDS, data_dir
from .data_layout import ensure_layout, load_calibration, raw_to_percent
from .decide import StateEngine, StateResult
from .mqtt_client import create_mqtt_client
from .mqtt_link import MQTTLink, MQTTTopics
from .mqtt_security import validate_command
from .sensors import SensorError, capture_image, read_moisture

logger = logging.getLogger(__name__)

DECISION_LOG_FIELDS = (
    "timestamp",
    "device_id",
    "sequence",
    "buffered",
    "leaf_class",
    "leaf_probability",
    "moisture_raw",
    "moisture_pct",
    "moisture_class",
    "quality_flags",
    "decision",
    "state",
    "state_reason",
)


@dataclass(frozen=True)
class Telemetry:
    device_id: str
    sequence: int
    timestamp: float
    raw: float
    percent: float
    delta: float
    air_temp_c: float | None
    air_humidity_pct: float | None
    quality_flags: tuple[str, ...]


def _finite_number(value, name: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number.") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return number


def parse_features(payload: str, received_at: float | None = None) -> Telemetry | None:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError("Telemetry is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError("Telemetry must be a JSON object.")
    buffered = data.get("buffered", False)
    if not isinstance(buffered, bool):
        raise ValueError("Telemetry buffered flag must be boolean.")
    if buffered:
        return None

    device_id = data.get("device_id")
    if not isinstance(device_id, str) or not device_id.strip():
        raise ValueError("Telemetry device_id is required.")
    sequence = data.get("sequence")
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
        raise ValueError("Telemetry sequence must be a non-negative integer.")
    timestamp_text = data.get("timestamp")
    if not isinstance(timestamp_text, str):
        raise ValueError("Telemetry timestamp is required.")
    try:
        timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Telemetry timestamp must be ISO-8601.") from exc
    if timestamp.tzinfo is None:
        raise ValueError("Telemetry timestamp must include a timezone.")
    timestamp_epoch = timestamp.timestamp()
    if received_at is not None and timestamp_epoch > received_at + 5:
        raise ValueError("Telemetry timestamp is too far in the future.")

    temp = data.get("air_temp_c")
    humidity = data.get("air_humidity_pct")
    quality_flags = data.get("quality_flags", [])
    if not isinstance(quality_flags, list) or not all(isinstance(flag, str) for flag in quality_flags):
        raise ValueError("Telemetry quality_flags must be a list of strings.")
    return Telemetry(
        device_id=device_id,
        sequence=sequence,
        timestamp=timestamp_epoch,
        raw=_finite_number(data.get("moisture_raw"), "moisture_raw", 0, 255),
        percent=_finite_number(data.get("moisture_pct"), "moisture_pct", 0, 100),
        delta=_finite_number(data.get("delta_pct", 0), "delta_pct", -100, 100),
        air_temp_c=None if temp is None else _finite_number(temp, "air_temp_c", -40, 85),
        air_humidity_pct=None if humidity is None else _finite_number(humidity, "air_humidity_pct", 0, 100),
        quality_flags=tuple(quality_flags),
    )


def _mqtt_publish(client, topic: str, payload: dict, qos: int, retain: bool = False) -> bool:
    try:
        info = client.publish(
            topic,
            json.dumps(payload, allow_nan=False),
            qos=qos,
            **({"retain": True} if retain else {}),
        )
    except (OSError, RuntimeError, ValueError) as exc:
        logger.error("Could not publish MQTT message to %s: %s", topic, exc)
        return False
    if info.rc != 0:
        logger.error("MQTT publish to %s was rejected with return code %s.", topic, info.rc)
        return False
    return True


def _start_network_loop(client, host: str, port: int, stop: threading.Event, link: MQTTLink | None = None):
    attempts = 0

    def run():
        nonlocal attempts
        while not stop.is_set():
            try:
                client.connect(host, port, keepalive=30)
                connect_deadline = time.monotonic() + 10.0
                while not stop.is_set() and not client.is_connected():
                    result = client.loop(timeout=1.0)
                    if result != 0:
                        raise ConnectionError(f"MQTT network loop returned {result}.")
                    if not client.is_connected() and time.monotonic() >= connect_deadline:
                        raise ConnectionError("MQTT broker did not complete the connection handshake.")
                if stop.is_set():
                    break
                attempts = 0
                while not stop.is_set():
                    result = client.loop(timeout=1.0)
                    if result != 0 or not client.is_connected():
                        raise ConnectionError(f"MQTT network loop returned {result}.")
                    attempts = 0
            except (OSError, RuntimeError, ValueError, ConnectionError) as exc:
                if stop.is_set():
                    break
                logger.warning("MQTT connection unavailable: %s", exc)
                if link is not None:
                    link.set_connected(False)
                    delay = link.reconnect_delay()
                else:
                    base = min(60.0, float(2 ** min(attempts, 6)))
                    attempts += 1
                    delay = min(60.0, base + random.random() * base * 0.1)
                stop.wait(delay)

    thread = threading.Thread(target=run, name="plant-health-mqtt", daemon=True)
    thread.start()
    return thread


def _append_row(path: Path, fields: tuple[str, ...], row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with path.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        if new_file:
            writer.writeheader()
        writer.writerow({field: row.get(field, "") for field in fields})


def _set_hat_state(state: str) -> None:
    try:
        from sense_hat import SenseHat
    except ImportError:
        return
    try:
        hat = SenseHat()
    except (OSError, RuntimeError) as exc:
        logger.warning("Sense HAT unavailable; cannot display %s: %s", state, exc)
        return
    colours = {
        "HEALTHY": (0, 180, 0),
        "NEEDS_ATTENTION": (220, 0, 0),
        "UNKNOWN": (0, 0, 180),
        "OFFLINE": (200, 80, 0),
        "ONLINE": (0, 0, 100),
        "DRY": (220, 0, 0),
        "ADEQUATE": (0, 180, 0),
        "WET": (220, 0, 0),
    }
    try:
        hat.clear(*colours.get(state, colours["UNKNOWN"]))
    except (OSError, RuntimeError) as exc:
        logger.warning("Could not update Sense HAT display: %s", exc)


def run_sense_node(home: Path, stop_event: threading.Event | None = None) -> None:
    """Run the sensor publisher. Credentials and TLS paths come from environment."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ensure_layout(home)
    calibration = load_calibration(home)
    if calibration is None:
        raise RuntimeError("Copy the verified data/moisture/calibration.json to the sense node before starting.")
    device_id = os.environ.get("PLANT_HEALTH_DEVICE_ID", "sense")
    session_id = os.environ.get("PLANT_HEALTH_SESSION_ID", datetime.now(timezone.utc).strftime("%Y%m%d"))
    client, host, port = create_mqtt_client(device_id)
    connected = threading.Event()
    display_override: dict[str, float | str] = {}
    display_lock = threading.Lock()
    link = MQTTLink(
        publish=lambda topic, payload, qos: client.publish(topic, payload, qos=qos).rc == 0,
        max_buffer=100,
    )
    sequence = 0
    previous_percent: float | None = None

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            logger.error("Sense node MQTT connection rejected: %s", reason_code)
            return
        connected.set()
        link.set_connected(True)
        client.subscribe(MQTTTopics.command, qos=1)
        _mqtt_publish(
            client,
            MQTTTopics.sense_status,
            {"device_id": device_id, "status": "online", "timestamp": datetime.now(timezone.utc).isoformat()},
            1,
            retain=True,
        )
        _set_hat_state("ONLINE")
        logger.info("Sense node connected to MQTT broker %s:%s", host, port)

    def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
        connected.clear()
        link.set_connected(False)
        _set_hat_state("OFFLINE")
        logger.warning("Sense node MQTT connection lost: %s", reason_code)

    def on_message(client, userdata, message):
        try:
            command = validate_command(message.payload.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            logger.warning("Rejected MQTT command: %s", exc)
            return
        with display_lock:
            display_override["state"] = command["state"]
            display_override["until"] = time.time() + float(command["duration_seconds"])

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.will_set(
        MQTTTopics.sense_status,
        json.dumps({"device_id": device_id, "status": "offline"}),
        qos=1,
        retain=True,
    )
    stopped = stop_event or threading.Event()
    network_stop = threading.Event()
    network_thread = _start_network_loop(client, host, port, network_stop, link)
    try:
        while not stopped.is_set():
            try:
                reading = read_moisture()
                percent = raw_to_percent(reading.raw, calibration)
                if percent is None:
                    raise RuntimeError("Sense node could not calculate calibrated moisture percent.")
                delta = 0.0 if previous_percent is None else percent - previous_percent
                previous_percent = percent
            except SensorError as exc:
                logger.error("Sense node sensor read failed: %s", exc)
                _set_hat_state("UNKNOWN")
                stopped.wait(MOISTURE_POLL_SECONDS)
                continue

            sequence += 1
            timestamp = datetime.now(timezone.utc).isoformat()
            flags = []
            if reading.air_temp_c is None:
                flags.append("MISSING_TEMPERATURE")
            if reading.air_humidity_pct is None:
                flags.append("MISSING_HUMIDITY")
            raw_payload = {
                "device_id": device_id,
                "session_id": session_id,
                "sequence": sequence,
                "timestamp": timestamp,
                "moisture_raw": reading.raw,
                "moisture_raw_unit": "PCF8591-counts",
                "source": reading.source,
                "quality_flags": flags,
                "buffered": False,
            }
            features_payload = {
                **raw_payload,
                "moisture_pct": percent,
                "moisture_pct_unit": "%",
                "delta_pct": delta,
                "air_temp_c": reading.air_temp_c,
                "air_temp_unit": "degC",
                "air_humidity_pct": reading.air_humidity_pct,
                "air_humidity_unit": "%RH",
            }
            _append_row(
                data_dir(home) / "moisture" / "telemetry.csv",
                tuple(features_payload),
                features_payload,
            )
            link.publish(MQTTTopics.raw, raw_payload, qos=0)
            link.publish(MQTTTopics.features, features_payload, qos=1)
            logger.info(
                "Sense sequence %s: moisture %.1f%% (%s); MQTT %s, buffer %s/100",
                sequence,
                percent,
                "online" if connected.is_set() else "offline",
                "connected" if connected.is_set() else "disconnected",
                len(link.buffer),
            )
            with display_lock:
                override_state = display_override.get("state")
                override_until = float(display_override.get("until", 0))
            if override_state and time.time() < override_until:
                _set_hat_state(str(override_state))
            elif not connected.is_set():
                _set_hat_state("OFFLINE")
            elif percent < 30:
                _set_hat_state("DRY")
            elif percent > 70:
                _set_hat_state("WET")
            else:
                _set_hat_state("ADEQUATE")
            stopped.wait(MOISTURE_POLL_SECONDS)
    finally:
        network_stop.set()
        client.disconnect()
        network_thread.join(timeout=3)


class DecisionNodeService:
    def __init__(
        self,
        home: Path,
        client,
        camera=capture_image,
        now=time.time,
        leaf_interval: float = LEAF_INTERVAL_SECONDS,
    ):
        from .leaf_model import load_leaf_model, predict_leaf
        from .moisture_model import load_moisture_model, predict_moisture

        self.home = home
        self.client = client
        self.camera = camera
        self.now = now
        self.leaf_interval = leaf_interval
        ensure_layout(home)
        self.calibration = load_calibration(home)
        if self.calibration is None:
            raise RuntimeError("The decide node needs data/moisture/calibration.json before processing telemetry.")
        self.leaf_model, self.threshold = load_leaf_model(home)
        self.moisture_model = load_moisture_model(home)
        self._predict_leaf = predict_leaf
        self._predict_moisture = predict_moisture
        self.engine = StateEngine()
        self.latest: Telemetry | None = None
        self.last_leaf: tuple[str, float] | None = None
        self.last_leaf_at: float | None = None
        self.last_moisture_class: str | None = None
        self.last_sequence: dict[str, int] = {}
        self.last_state = self.engine.current
        self.last_result = StateResult("UNKNOWN", "Required reading missing or stale")
        self.expected_device_id = os.environ.get("PLANT_HEALTH_SENSE_DEVICE_ID", "sense")

    def process_payload(self, payload: str) -> None:
        now = self.now()
        telemetry = parse_features(payload, received_at=now)
        if telemetry is None:
            logger.info("Ignored buffered telemetry; it cannot refresh sensor state.")
            return
        if telemetry.device_id != self.expected_device_id:
            raise ValueError(f"Unexpected sense-node telemetry device {telemetry.device_id!r}.")
        calibrated = raw_to_percent(telemetry.raw, self.calibration)
        if calibrated is None or abs(calibrated - telemetry.percent) > 1:
            raise ValueError("Sense and decide node moisture calibration values do not match.")
        previous_sequence = self.last_sequence.get(telemetry.device_id, -1)
        if telemetry.sequence <= previous_sequence:
            logger.warning("Ignored duplicate/out-of-order sequence %s", telemetry.sequence)
            return
        if now - telemetry.timestamp > self.engine.moisture_stale_seconds:
            logger.info("Ignored stale telemetry sequence %s", telemetry.sequence)
            self.last_sequence[telemetry.device_id] = telemetry.sequence
            self.refresh()
            return

        moisture_class, _ = self._predict_moisture(
            self.moisture_model,
            telemetry.percent,
            telemetry.delta,
            self._environment_feature(telemetry.air_temp_c, 2),
            self._environment_feature(telemetry.air_humidity_pct, 3),
        )
        self.latest = telemetry
        self.last_sequence[telemetry.device_id] = telemetry.sequence
        should_infer = (
            self.last_leaf is None
            or moisture_class != self.last_moisture_class
            or self.last_leaf_at is None
            or now - self.last_leaf_at >= self.leaf_interval
        )
        if should_infer:
            try:
                image = self.camera()
                leaf_class, probability, _ = self._predict_leaf(self.leaf_model, image)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
                image.convert("RGB").save(
                    data_dir(self.home) / "live" / "images" / f"{stamp}.jpg",
                    format="JPEG",
                    quality=95,
                )
                self.last_leaf = (leaf_class, probability)
                self.last_leaf_at = now
            except (SensorError, OSError, ValueError) as exc:
                logger.error("Decide node camera/inference cycle failed: %s", exc)
        self.last_moisture_class = moisture_class
        self.refresh()
        self._append_live_row(telemetry, moisture_class)

    def _append_live_row(self, telemetry: Telemetry | None, moisture_class: str | None) -> None:
        if self.last_leaf is None:
            leaf_class, probability = "Unknown", None
        else:
            leaf_class, probability = self.last_leaf
        result = self.last_result
        _append_row(
            data_dir(self.home) / "live" / "log.csv",
            DECISION_LOG_FIELDS,
            {
                "timestamp": (
                    datetime.now(timezone.utc).isoformat()
                    if telemetry is None
                    else datetime.fromtimestamp(telemetry.timestamp, timezone.utc).isoformat()
                ),
                "device_id": "" if telemetry is None else telemetry.device_id,
                "sequence": "" if telemetry is None else telemetry.sequence,
                "buffered": False,
                "leaf_class": leaf_class,
                "leaf_probability": "" if probability is None else f"{probability:.4f}",
                "moisture_raw": "" if telemetry is None else f"{telemetry.raw:.4f}",
                "moisture_pct": "" if telemetry is None else f"{telemetry.percent:.4f}",
                "moisture_class": moisture_class or "Unknown",
                "quality_flags": "" if telemetry is None else ";".join(telemetry.quality_flags),
                "decision": result.label,
                "state": result.label,
                "state_reason": result.reason,
            },
        )

    def refresh(self) -> None:
        now = self.now()
        telemetry = self.latest
        moisture_class = None
        if telemetry is not None:
            moisture_class, _ = self._predict_moisture(
                self.moisture_model,
                telemetry.percent,
                telemetry.delta,
                self._environment_feature(telemetry.air_temp_c, 2),
                self._environment_feature(telemetry.air_humidity_pct, 3),
            )
        leaf_class, probability = (None, None) if self.last_leaf is None else self.last_leaf
        result = self.engine.evaluate(
            moisture_class,
            None if telemetry is None else telemetry.timestamp,
            leaf_class,
            probability,
            self.last_leaf_at,
            self.threshold,
            now,
        )
        self.last_result = result
        if result.label != self.last_state:
            self.engine.log_change(self.home, result)
            self.last_state = result.label
            logger.info("Decide node state changed to %s: %s", result.label, result.reason)
            _set_hat_state(result.label)
            _mqtt_publish(
                self.client,
                MQTTTopics.decide_status,
                {
                    "state": result.label,
                    "reason": result.reason,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
                qos=1,
                retain=True,
            )

    def _environment_feature(self, value: float | None, index: int) -> float:
        if value is not None:
            return value
        means = self.moisture_model.get("mean", [])
        if len(means) > index and math.isfinite(float(means[index])):
            return float(means[index])
        return 0.0

    def apply_override(self, state: str, duration: float) -> bool:
        if isinstance(duration, bool) or not math.isfinite(duration) or duration > 30 or duration < 0:
            raise ValueError("Override duration must be between 0 and 30 seconds.")
        self.engine.override_seconds = duration
        if not self.engine.set_override(state, now=self.now()):
            raise ValueError(f"Unsupported override state: {state}")
        result = StateResult(state, "Manual override active", True)
        self.engine.log_change(self.home, result)
        self.last_state = state
        self.last_result = result
        _set_hat_state(state)
        command_published = _mqtt_publish(
            self.client,
            MQTTTopics.command,
            {
                "state": state,
                "duration_seconds": duration,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
            qos=1,
        )
        _mqtt_publish(
            self.client,
            MQTTTopics.decide_status,
            {"state": state, "reason": result.reason, "timestamp": datetime.now(timezone.utc).isoformat()},
            qos=1,
            retain=True,
        )
        return command_published


def run_decide_node(
    home: Path,
    dashboard_host: str = "127.0.0.1",
    dashboard_port: int = 5000,
    stop_event: threading.Event | None = None,
) -> None:
    from .dashboard import create_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    device_id = os.environ.get("PLANT_HEALTH_DEVICE_ID", "decide")
    client, host, port = create_mqtt_client(device_id)
    service = DecisionNodeService(home, client)
    messages: queue.Queue[bytes] = queue.Queue(maxsize=200)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            logger.error("Decide node MQTT connection rejected: %s", reason_code)
            return
        client.subscribe([(MQTTTopics.features, 1), (MQTTTopics.sense_status, 1)])
        logger.info("Decide node connected to MQTT broker %s:%s", host, port)
        _mqtt_publish(
            client,
            MQTTTopics.decide_status,
            {"device_id": device_id, "status": "online", "timestamp": datetime.now(timezone.utc).isoformat()},
            qos=1,
            retain=True,
        )

    def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
        logger.warning("Decide node MQTT connection lost: %s", reason_code)

    def on_message(client, userdata, message):
        if message.topic != MQTTTopics.features:
            logger.info("Sense node status: %s", message.payload.decode("utf-8", errors="replace"))
            return
        try:
            messages.put_nowait(message.payload)
        except queue.Full:
            logger.error("Decide node telemetry queue full; dropping incoming QoS 1 message.")

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.will_set(
        MQTTTopics.decide_status,
        json.dumps({"device_id": device_id, "status": "offline"}),
        qos=1,
        retain=True,
    )
    network_stop = threading.Event()
    network_thread = _start_network_loop(client, host, port, network_stop)

    app = create_app(home, engine=service.engine, on_override=service.apply_override)
    dashboard = threading.Thread(
        target=lambda: app.run(host=dashboard_host, port=dashboard_port, use_reloader=False),
        name="plant-health-dashboard",
        daemon=True,
    )
    dashboard.start()
    stopped = stop_event or threading.Event()
    try:
        while not stopped.is_set():
            try:
                payload = messages.get(timeout=0.25)
                try:
                    service.process_payload(payload.decode("utf-8"))
                except (UnicodeDecodeError, ValueError) as exc:
                    logger.warning("Rejected incoming MQTT telemetry: %s", exc)
                messages.task_done()
            except queue.Empty:
                latest = service.latest
                now = service.now()
                if (
                    (
                        service.last_result.override_active
                        and not service.engine.override_active
                    )
                    or (
                        not service.engine.override_active
                        and service.engine.current != "UNKNOWN"
                        and (
                        latest is None
                        or now - latest.timestamp > service.engine.moisture_stale_seconds
                        or service.last_leaf_at is None
                        or now - service.last_leaf_at > service.engine.leaf_stale_seconds
                        )
                    )
                ):
                    service.refresh()
    finally:
        network_stop.set()
        client.disconnect()
        network_thread.join(timeout=3)
