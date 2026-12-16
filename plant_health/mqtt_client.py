from __future__ import annotations

import os

import paho.mqtt.client as mqtt

from .mqtt_security import configure_mqtt_tls, validate_mqtt_credentials


def create_mqtt_client(device_id: str | None = None) -> tuple[mqtt.Client, str, int]:
    host = os.environ.get("PLANT_HEALTH_MQTT_HOST", "").strip()
    if not host:
        raise RuntimeError("Set PLANT_HEALTH_MQTT_HOST to the decision-node broker hostname.")
    try:
        port = int(os.environ.get("PLANT_HEALTH_MQTT_PORT", "8883"))
    except ValueError as exc:
        raise RuntimeError("PLANT_HEALTH_MQTT_PORT must be an integer.") from exc
    if not 1 <= port <= 65535:
        raise RuntimeError("PLANT_HEALTH_MQTT_PORT must be between 1 and 65535.")

    identity = device_id or os.environ.get("PLANT_HEALTH_DEVICE_ID", "").strip()
    username = os.environ.get("PLANT_HEALTH_MQTT_USERNAME", "").strip()
    password = os.environ.get("PLANT_HEALTH_MQTT_PASSWORD", "")
    validate_mqtt_credentials(identity, username, password)

    ca_file = os.environ.get("PLANT_HEALTH_MQTT_CA", "").strip()
    cert_file = os.environ.get("PLANT_HEALTH_MQTT_CERT", "").strip()
    key_file = os.environ.get("PLANT_HEALTH_MQTT_KEY", "").strip()
    if not ca_file or not cert_file or not key_file:
        raise RuntimeError(
            "Set PLANT_HEALTH_MQTT_CA, PLANT_HEALTH_MQTT_CERT, and PLANT_HEALTH_MQTT_KEY."
        )

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=identity,
        protocol=mqtt.MQTTv311,
    )
    client.username_pw_set(username, password)
    configure_mqtt_tls(client, ca_file, cert_file, key_file)
    client.reconnect_delay_set(min_delay=1, max_delay=60)
    return client, host, port
