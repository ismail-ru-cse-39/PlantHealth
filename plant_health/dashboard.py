from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, send_file, url_for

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

    def latest_photo() -> Path | None:
        image_dir = data_dir(home) / "live" / "images"
        photos = [
            path
            for path in image_dir.glob("*.jpg")
            if path.is_file() and not path.is_symlink()
        ]
        return max(photos, key=lambda path: path.stat().st_mtime_ns, default=None)

    def render_dashboard(error: str | None = None, notice: str | None = None):
        row, state, reason = snapshot()
        photo = latest_photo()
        age = data_age(row)
        state_class = {
            "HEALTHY": "healthy",
            "NEEDS_ATTENTION": "attention",
            "UNKNOWN": "unknown",
        }.get(state, "unknown")
        return render_template(
            "dashboard.html",
            row=row,
            state=state,
            state_class=state_class,
            reason=reason,
            age=age,
            photo_available=photo is not None,
            photo_mtime=0 if photo is None else photo.stat().st_mtime_ns,
            error=error,
            notice=notice,
        )

    @app.get("/")
    def index():
        notices = {
            "override": "Override accepted.",
            "offline": "Override was not published. Check the MQTT connection.",
        }
        return render_dashboard(notice=notices.get(request.args.get("notice")))

    @app.get("/latest-image")
    def latest_image():
        photo = latest_photo()
        if photo is None:
            return "No live image is available.", 404
        response = send_file(photo, mimetype="image/jpeg", conditional=True)
        response.headers["Cache-Control"] = "no-store, max-age=0"
        return response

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
        is_json = request.is_json
        command_published = None
        try:
            if is_json:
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
            if not is_json:
                return render_dashboard(error=str(exc)), 400
            return jsonify({"error": str(exc)}), 400
        if not is_json:
            notice = "offline" if command_published is False else "override"
            return redirect(url_for("index", notice=notice), code=303)
        return jsonify({
            "state": command["state"],
            "duration_seconds": duration,
            "command_published": command_published,
        })

    return app
