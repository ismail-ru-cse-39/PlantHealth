#!/bin/sh
cd "$(dirname "$0")" || exit 1

# Raspberry Pi OS marks the system Python as externally managed, so pip
# cannot install torch there. A project virtual environment is allowed.
# --system-site-packages keeps the apt packages Picamera2 and smbus visible.
PY=".venv/bin/python"
if [ ! -x "$PY" ]; then
  if ! python3 -m venv --system-site-packages .venv; then
    echo "Could not create .venv. On the Raspberry Pi run:"
    echo "  sudo apt install -y python3-venv python3-pip"
    exit 1
  fi
fi

if [ "$1" = "sense" ]; then
  if ! "$PY" -c "import paho.mqtt.client, PIL" >/dev/null 2>&1; then
    echo "Installing sensor-node MQTT dependency into .venv"
    "$PY" -m pip install -r requirements-sense.txt || exit 1
  fi
elif ! "$PY" -c "import torch, torchvision, PIL, numpy" >/dev/null 2>&1; then
  echo "Installing project dependencies into .venv"
  "$PY" -m pip install -r requirements.txt || exit 1
fi

exec "$PY" -m plant_health "$@"
