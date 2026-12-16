from __future__ import annotations

import json
import math
import ssl
from pathlib import Path


ALLOWED_STATES = {"HEALTHY", "NEEDS_ATTENTION", "UNKNOWN"}


def validate_mqtt_credentials(device_id: str, username: str, password: str) -> None:
    if not device_id or not username or not password:
        raise ValueError("MQTT device ID, username and password are required.")
    if username in {"admin", "guest", "pi"} or device_id in {"pi", "default"}:
        raise ValueError("Use a unique MQTT credential; default credentials are not allowed.")


def configure_mqtt_tls(
    client,
    ca_file: str,
    cert_file: str,
    key_file: str,
) -> None:
    ca = Path(ca_file)
    cert = Path(cert_file)
    key = Path(key_file)
    if not ca.is_file():
        raise FileNotFoundError(f"CA certificate not found: {ca}")
    if not cert.is_file():
        raise FileNotFoundError(f"Client certificate not found: {cert}")
    if not key.is_file():
        raise FileNotFoundError(f"Client key not found: {key}")
    client.tls_set(
        ca_certs=str(ca),
        certfile=str(cert),
        keyfile=str(key),
        tls_version=ssl.PROTOCOL_TLS_CLIENT,
    )
    client.tls_insecure_set(False)


def validate_command(payload: str) -> dict:
    try:
        command = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError("Command is not valid JSON.") from exc
    if not isinstance(command, dict):
        raise ValueError("Command must be a JSON object.")
    state = command.get("state")
    duration = command.get("duration_seconds")
    if state not in ALLOWED_STATES:
        raise ValueError("Command state is not allowed.")
    if (
        not isinstance(duration, (int, float))
        or isinstance(duration, bool)
        or not math.isfinite(duration)
        or duration < 0
        or duration > 30
    ):
        raise ValueError("Command duration_seconds must be between 0 and 30.")
    return command


MOSQUITTO_ACL_TEMPLATE = """\
user sense
topic write plant/sense/#
topic read plant/decide/command

user decide
topic read plant/sense/#
topic write plant/decide/#
"""
