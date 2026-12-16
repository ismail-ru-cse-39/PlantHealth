from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, request

from .config import data_dir
from .decide import StateEngine
from .mqtt_security import validate_command


def create_app(home: Path, engine: StateEngine | None = None) -> Flask:
    app = Flask(__name__)
    engine = engine or StateEngine()

    def live_row() -> dict:
        path = data_dir(home) / "live" / "log.csv"
        if not path.exists():
            return {}
        with path.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        return rows[-1] if rows else {}

    @app.get("/")
    def index():
        row = live_row()
        state = row.get("state") or engine.current
        return (
            "<html><head><title>Plant Health</title></head><body>"
            "<h1>Plant Health</h1>"
            f"<p><strong>State:</strong> {state}</p>"
            f"<p><strong>Reason:</strong> {row.get('state_reason') or 'No live reading yet'}</p>"
            f"<p><strong>Leaf:</strong> {row.get('leaf_class') or 'Unknown'} "
            f"({row.get('leaf_probability') or 'N/A'})</p>"
            f"<p><strong>Moisture:</strong> {row.get('moisture_class') or 'Unknown'} "
            f"{row.get('moisture_pct') or ''}</p>"
            "<form method='post' action='/api/override'>"
            "<select name='state'><option>HEALTHY</option>"
            "<option>NEEDS_ATTENTION</option><option>UNKNOWN</option></select>"
            "<input name='duration_seconds' type='number' value='30' min='0'>"
            "<button type='submit'>Apply override</button></form>"
            "</body></html>"
        )

    @app.get("/api/status")
    def status():
        row = live_row()
        return jsonify({
            "state": row.get("state") or engine.current,
            "reason": row.get("state_reason") or "No live reading yet",
            "leaf": {
                "class": row.get("leaf_class") or "Unknown",
                "probability": row.get("leaf_probability") or None,
            },
            "moisture": {
                "class": row.get("moisture_class") or "Unknown",
                "percent": row.get("moisture_pct") or None,
            },
            "timestamp": row.get("timestamp"),
            "override_active": engine._override_state is not None,
        })

    @app.post("/api/override")
    def override():
        if request.is_json:
            payload = request.get_json(silent=True) or {}
            command = validate_command(request.get_data(as_text=True))
        else:
            command = validate_command(
                __import__("json").dumps({
                    "state": request.form.get("state", ""),
                    "duration_seconds": float(request.form.get("duration_seconds", "30")),
                })
            )
        duration = float(command["duration_seconds"])
        engine.override_seconds = duration
        engine.set_override(command["state"], now=datetime.now(timezone.utc).timestamp())
        return jsonify({"state": command["state"], "duration_seconds": duration})

    return app
