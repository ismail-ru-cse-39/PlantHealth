from __future__ import annotations

import json
import random
from collections import deque
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class MQTTTopics:
    raw = "plant/pi-a/telemetry/raw"
    features = "plant/pi-a/telemetry/features"
    status_a = "plant/pi-a/status"
    status_b = "plant/pi-b/status"
    command = "plant/pi-b/command"


class MQTTLink:
    """Bounded MQTT replay buffer with exponential reconnect back-off."""

    def __init__(
        self,
        publish: Callable[[str, str, int], object] | None = None,
        max_buffer: int = 100,
        random_source: Callable[[], float] | None = None,
    ):
        self.publish_now = publish
        self.max_buffer = max_buffer
        self._random = random_source or random.random
        self.connected = False
        self.buffer: deque[tuple[str, str, int]] = deque(maxlen=max_buffer)
        self.handlers: list[tuple[str, Callable[[str, dict, int], object]]] = []
        self.reconnect_attempt = 0

    def set_connected(self, connected: bool) -> None:
        self.connected = connected
        if connected:
            self.reconnect_attempt = 0
            self.flush()

    def reconnect_delay(self) -> float:
        base = min(60.0, 1.0 * (2 ** min(self.reconnect_attempt, 6)))
        self.reconnect_attempt += 1
        return base + self._random() * base * 0.1

    def publish(self, topic: str, payload: dict, qos: int = 0) -> bool:
        message = dict(payload)
        if self.connected and self.publish_now is not None:
            sent = self.publish_now(topic, json.dumps(message), qos)
            return sent is not False
        self.buffer.append((topic, json.dumps(message), qos))
        return False

    def subscribe(self, pattern: str, handler: Callable[[str, dict, int], object]) -> None:
        self.handlers.append((pattern, handler))
        client = getattr(self, "client", None)
        if client is not None and self.connected:
            client.subscribe(pattern)

    def deliver(self, topic: str, payload: dict, qos: int = 0) -> None:
        for pattern, handler in self.handlers:
            if topic_matches(pattern, topic):
                handler(topic, payload, qos)

    def flush(self) -> int:
        if not self.connected or self.publish_now is None:
            return 0
        sent = 0
        while self.buffer:
            topic, serialized, qos = self.buffer[0]
            payload = json.loads(serialized)
            payload["buffered"] = True
            try:
                result = self.publish_now(topic, json.dumps(payload), qos)
            except Exception:
                break
            if result is False:
                break
            self.buffer.popleft()
            sent += 1
        return sent


def topic_matches(pattern: str, topic: str) -> bool:
    if pattern.endswith("/#"):
        prefix = pattern[:-2]
        return topic == prefix or topic.startswith(prefix + "/")
    return pattern == topic


class MemoryBroker:
    """In-process stand-in for the tests. A real Pi uses open_mqtt_link."""

    def __init__(self):
        self.handlers: list[tuple[str, Callable[[str, dict, int], object]]] = []
        self.connected = True

    def subscribe(self, pattern: str, handler: Callable[[str, dict, int], object]) -> None:
        self.handlers.append((pattern, handler))

    def publish(self, topic: str, payload: dict, qos: int = 0) -> bool:
        encoded = json.loads(json.dumps(payload))
        for pattern, handler in self.handlers:
            if topic_matches(pattern, topic):
                handler(topic, encoded, qos)
        return True

    def set_connected(self, connected: bool) -> None:
        self.connected = connected


def open_mqtt_link(client_id: str) -> MQTTLink:
    """Connect with mutual TLS when certificates are configured. Otherwise stay offline and buffer."""
    import os

    link = MQTTLink()
    ca = os.environ.get("PLANT_HEALTH_MQTT_CA", "")
    cert = os.environ.get("PLANT_HEALTH_MQTT_CERT", "")
    key = os.environ.get("PLANT_HEALTH_MQTT_KEY", "")
    allow_plain = os.environ.get("PLANT_HEALTH_MQTT_ALLOW_PLAINTEXT", "") == "1"
    if not (ca and cert and key) and not allow_plain:
        return link
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        return link
    from .mqtt_security import configure_mqtt_tls

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id=client_id)
    except Exception:
        client = mqtt.Client(client_id=client_id)
    if ca and cert and key:
        configure_mqtt_tls(client, ca, cert, key)
        port = int(os.environ.get("PLANT_HEALTH_MQTT_PORT", "8883"))
    else:
        port = int(os.environ.get("PLANT_HEALTH_MQTT_PORT", "1883"))
    host = os.environ.get("PLANT_HEALTH_MQTT_HOST", "127.0.0.1")

    def on_connect(_client, _userdata, _flags, reason_code, _properties=None):
        ok = reason_code == 0 or getattr(reason_code, "value", reason_code) == 0
        link.set_connected(bool(ok))
        if ok:
            for pattern, _handler in link.handlers:
                _client.subscribe(pattern)

    def on_message(_client, _userdata, message):
        try:
            payload = json.loads(message.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        link.deliver(message.topic, payload, message.qos)

    client.on_connect = on_connect
    client.on_message = on_message
    link.client = client
    link.publish_now = lambda topic, payload, qos: client.publish(topic, payload, qos=qos) or True
    try:
        client.connect(host, port, keepalive=30)
        client.loop_start()
    except Exception:
        link.set_connected(False)
    return link
