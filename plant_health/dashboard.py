from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, request

from .config import data_dir
from .decide import StateEngine
from .mqtt_security import validate_command


def create_app(home: Path, engine: StateEngine | None = None, on_override=None) -> Flask:
    app = Flask(__name__)
    runtime_engine = engine is not None
    engine = engine or StateEngine()

    def live_row() -> dict:
        path = data_dir(home) / "live" / "log.csv"
        if not path.exists():
            return {}
        with path.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        return rows[-1] if rows else {}

    def snapshot() -> tuple[dict, str, str]:
        row = live_row()
        if not runtime_engine:
            return row, row.get("state") or engine.current, row.get("state_reason") or "No live reading yet"
        state = engine.current
        if engine.override_active:
            reason = "Manual override active"
        elif row.get("state") == state:
            reason = row.get("state_reason") or "No state reason recorded"
        else:
            reason = "Waiting for current telemetry"
        return row, state, reason

    def data_age(row: dict) -> float | None:
        timestamp = row.get("timestamp")
        if not timestamp:
            return None
        try:
            recorded = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            return None
        if recorded.tzinfo is None:
            return None
        return max(0.0, (datetime.now(timezone.utc) - recorded).total_seconds())

    @app.get("/")
    def index():
        row, state, reason = snapshot()
        return (
            "<html><head><title>Plant Health</title></head><body>"
            "<h1>Plant Health</h1>"
            f"<p><strong>State:</strong> {state}</p>"
            f"<p><strong>Reason:</strong> {reason}</p>"
            f"<p><strong>Leaf:</strong> {row.get('leaf_class') or 'Unknown'} "
            f"({row.get('leaf_probability') or 'N/A'})</p>"
            f"<p><strong>Moisture:</strong> {row.get('moisture_class') or 'Unknown'} "
            f"{row.get('moisture_pct') or ''}</p>"
            f"<p><strong>Data age:</strong> "
            f"{'Unknown' if data_age(row) is None else f'{data_age(row):.1f} seconds'}</p>"
            "<form method='post' action='/api/override'>"
            "<select name='state'><option>HEALTHY</option>"
            "<option>NEEDS_ATTENTION</option><option>UNKNOWN</option></select>"
            "<input name='duration_seconds' type='number' value='30' min='0'>"
            "<button type='submit'>Apply override</button></form>"
            "</body></html>"
        )

    @app.get("/api/status")
    def status():
        row, state, reason = snapshot()
        return jsonify({
            "state": state,
            "reason": reason,
            "leaf": {
                "class": row.get("leaf_class") or "Unknown",
                "probability": row.get("leaf_probability") or None,
            },
            "moisture": {
                "class": row.get("moisture_class") or "Unknown",
                "percent": row.get("moisture_pct") or None,
            },
            "timestamp": row.get("timestamp"),
            "data_age_seconds": data_age(row),
            "device_id": row.get("device_id"),
            "sequence": row.get("sequence"),
            "override_active": engine.override_active,
        })

    @app.post("/api/override")
    def override():
        command_published = None
        try:
            if request.is_json:
                command = validate_command(request.get_data(as_text=True))
            else:
                duration = float(request.form.get("duration_seconds", "30"))
                command = validate_command(json.dumps({
                    "state": request.form.get("state", ""),
                    "duration_seconds": duration,
                }))
            duration = float(command["duration_seconds"])
            if on_override is None:
                engine.override_seconds = duration
                engine.set_override(command["state"], now=datetime.now(timezone.utc).timestamp())
            else:
                command_published = on_override(command["state"], duration)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({
            "state": command["state"],
            "duration_seconds": duration,
            "command_published": command_published,
        })

    return app
