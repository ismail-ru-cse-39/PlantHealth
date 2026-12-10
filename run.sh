#!/bin/sh
cd "$(dirname "$0")" || exit 1
if ! python3 -c "import torch, torchvision, PIL, numpy" >/dev/null 2>&1; then
  python3 -m pip install --user -r requirements.txt || exit 1
fi
exec python3 -m plant_health "$@"
