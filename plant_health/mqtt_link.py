from __future__ import annotations

import json
import logging
import random
import threading
from collections import deque
from dataclasses import dataclass
from typing import Callable

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MQTTTopics:
    raw = "plant/sense/telemetry/raw"
    features = "plant/sense/telemetry/features"
    sense_status = "plant/sense/status"
    decide_status = "plant/decide/status"
    command = "plant/decide/command"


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
        self.reconnect_attempt = 0
        self._lock = threading.Lock()

    def set_connected(self, connected: bool) -> None:
        with self._lock:
            self.connected = connected
        if connected:
            self.reconnect_attempt = 0
            self.flush()

    def reconnect_delay(self) -> float:
        base = min(60.0, 1.0 * (2 ** min(self.reconnect_attempt, 6)))
        self.reconnect_attempt += 1
        return min(60.0, base + self._random() * base * 0.1)

    def publish(self, topic: str, payload: dict, qos: int = 0) -> bool:
        message = dict(payload)
        serialized = json.dumps(message, allow_nan=False)
        with self._lock:
            connected = self.connected
            publisher = self.publish_now
        if connected and publisher is not None:
            try:
                if publisher(topic, serialized, qos) is not False:
                    return True
            except Exception as exc:
                logger.warning("MQTT publish failed; buffering message: %s", exc)
        with self._lock:
            self.buffer.append((topic, serialized, qos))
        return False

    def flush(self) -> int:
        sent = 0
        while True:
            with self._lock:
                if not self.connected or self.publish_now is None or not self.buffer:
                    return sent
                topic, serialized, qos = self.buffer[0]
                publisher = self.publish_now
            payload = json.loads(serialized)
            payload["buffered"] = True
            try:
                result = publisher(topic, json.dumps(payload, allow_nan=False), qos)
            except Exception as exc:
                logger.warning("MQTT replay stopped after publish error: %s", exc)
                return sent
            if result is False:
                return sent
            with self._lock:
                if self.buffer and self.buffer[0] == (topic, serialized, qos):
                    self.buffer.popleft()
            sent += 1
