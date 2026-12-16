from __future__ import annotations

import json
import random
import time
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
