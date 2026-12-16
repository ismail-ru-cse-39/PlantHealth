from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
import json
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from plant_health.collect import collect_sample
from plant_health.commands import test_project, train_project
from plant_health.data_layout import (
    list_leaf_images,
    load_split,
    raw_to_percent,
    read_moisture_rows,
    ensure_layout,
    update_split,
)
from plant_health.decide import StateEngine, StateResult, final_decision
from plant_health.live import run_live
from plant_health.moisture_model import fit_moisture, predict_moisture
from plant_health.mqtt_link import MQTTLink
from plant_health.mqtt_security import validate_command, validate_mqtt_credentials
from plant_health.dashboard import create_app
from plant_health.mqtt_nodes import DecisionNodeService, parse_features
from plant_health.sensors import MoistureReading


def _image(color):
    return Image.new("RGB", (32, 32), color)


class MQTTLinkTests(unittest.TestCase):
    def test_buffer_limit_and_replay_timestamp(self):
        link = MQTTLink(max_buffer=100)
        for index in range(105):
            link.publish("plant/sense/telemetry/raw", {"timestamp": index, "sequence": index}, qos=0)
        self.assertEqual(len(link.buffer), 100)
        oldest = json.loads(link.buffer[0][1])
        self.assertEqual(oldest["sequence"], 5)

        sent = []
        link.publish_now = lambda topic, payload, qos: sent.append((topic, json.loads(payload), qos)) or True
        link.set_connected(True)
        self.assertEqual(len(sent), 100)
        self.assertEqual(sent[0][1]["sequence"], 5)
        self.assertTrue(sent[0][1]["buffered"])

    def test_reconnect_backoff_is_bounded_and_incremental(self):
        link = MQTTLink(random_source=lambda: 0.5)
        first = link.reconnect_delay()
        second = link.reconnect_delay()
        for _ in range(20):
            delay = link.reconnect_delay()
            self.assertLessEqual(delay, 66.0)
        self.assertEqual(first, 1.05)
        self.assertGreater(second, first)

    def test_security_rejects_defaults_and_malformed_commands(self):
        with self.assertRaises(ValueError):
            validate_mqtt_credentials("pi", "guest", "password")
        with self.assertRaises(ValueError):
            validate_command("{bad json")
        with self.assertRaises(ValueError):
            validate_command(json.dumps({"state": "EXIT", "duration_seconds": 30}))
        command = validate_command(json.dumps({"state": "HEALTHY", "duration_seconds": 30}))
        self.assertEqual(command["state"], "HEALTHY")


class MQTTProtocolTests(unittest.TestCase):
    def test_feature_payload_validation_and_replay_rejection(self):
        now = 1_797_441_600.0
        payload = {
            "device_id": "sense",
            "sequence": 7,
            "timestamp": "2026-12-16T14:00:00+00:00",
            "moisture_raw": 120,
            "moisture_pct": 45.5,
            "delta_pct": -1.5,
            "air_temp_c": None,
            "air_humidity_pct": 52,
        }
        reading = parse_features(json.dumps(payload), received_at=now)
        self.assertEqual(reading.device_id, "sense")
        self.assertEqual(reading.sequence, 7)
        self.assertIsNone(reading.air_temp_c)

        payload["buffered"] = True
        self.assertIsNone(parse_features(json.dumps(payload), received_at=now))
        payload["buffered"] = False
        payload["moisture_pct"] = 120
        with self.assertRaises(ValueError):
            parse_features(json.dumps(payload), received_at=now)

    def test_decide_runtime_ignores_replay_and_expires_to_unknown(self):
        class PublishInfo:
            rc = 0

        class FakeClient:
            def __init__(self):
                self.published = []

            def publish(self, topic, payload, qos, **kwargs):
                self.published.append((topic, json.loads(payload), qos))
                return PublishInfo()

        with tempfile.TemporaryDirectory(prefix="plant-health-pib-") as directory:
            home = Path(directory)
            ensure_layout(home)
            clock = [datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc).timestamp()]
            client = FakeClient()
            service = DecisionNodeService.__new__(DecisionNodeService)
            service.home = home
            service.client = client
            service.camera = lambda: _image((20, 140, 20))
            service.now = lambda: clock[0]
            service.leaf_interval = 600
            service.calibration = {"dry_raw": 200, "wet_raw": 0}
            service.leaf_model = object()
            service.threshold = 0.6
            service.moisture_model = object()
            service._predict_leaf = lambda model, image: ("Healthy", 0.95, {})
            service._predict_moisture = lambda model, percent, delta, temp, humidity: ("Adequate", {})
            service.engine = StateEngine(hysteresis=3)
            service.latest = None
            service.last_leaf = None
            service.last_leaf_at = None
            service.last_moisture_class = None
            service.last_sequence = {}
            service.last_state = "UNKNOWN"
            service.last_result = StateResult("UNKNOWN", "Required reading missing or stale")
            service.expected_device_id = "sense"

            for sequence in (1, 2, 3):
                payload = {
                    "device_id": "sense",
                    "sequence": sequence,
                    "timestamp": datetime.fromtimestamp(clock[0], timezone.utc).isoformat(),
                    "moisture_raw": 100,
                    "moisture_pct": 50,
                    "delta_pct": 0,
                    "air_temp_c": 20,
                    "air_humidity_pct": 50,
                }
                service.process_payload(json.dumps(payload))
            self.assertEqual(service.engine.current, "HEALTHY")

            replay = {
                **payload,
                "sequence": 4,
                "buffered": True,
            }
            service.process_payload(json.dumps(replay))
            self.assertEqual(service.last_sequence["sense"], 3)

            clock[0] += 16
            service.refresh()
            self.assertEqual(service.engine.current, "UNKNOWN")
            self.assertTrue(any(topic == "plant/decide/status" for topic, _, _ in client.published))


class DecisionTests(unittest.TestCase):
    def test_state_engine_priority_freshness_and_hysteresis(self):
        engine = StateEngine(hysteresis=3)
        first = engine.evaluate("Dry", 100, "Healthy", 0.95, 100, now=110)
        self.assertEqual(first.label, "UNKNOWN")
        self.assertEqual(
            engine.evaluate("Dry", 100, "Healthy", 0.95, 100, now=110).label,
            "UNKNOWN",
        )
        stale = engine.evaluate("Dry", 50, "Healthy", 0.95, 100, now=110)
        self.assertEqual(stale.label, "UNKNOWN")

        attention = StateEngine(hysteresis=3)
        for index in range(3):
            result = attention.evaluate("Dry", 100 + index, "Healthy", 0.95, 100 + index, now=110)
        self.assertEqual(result.label, "NEEDS_ATTENTION")

    def test_manual_override_expires(self):
        engine = StateEngine(hysteresis=1, override_seconds=30)
        self.assertTrue(engine.set_override("HEALTHY", now=100))
        active = engine.evaluate("Dry", 100, "Healthy", 0.95, 100, now=110)
        self.assertEqual(active.label, "HEALTHY")
        self.assertTrue(active.override_active)
        expired = engine.evaluate("Dry", 131, "Healthy", 0.95, 131, now=131)
        self.assertEqual(expired.label, "NEEDS_ATTENTION")

    def test_healthy_requires_both_signals(self):
        healthy = final_decision("Healthy", 0.91, "Adequate", 48, 0.80)
        self.assertEqual(healthy.label, "Healthy")
        self.assertIn("Healthy", healthy.render())

        dry = final_decision("Healthy", 0.95, "Dry", 18, 0.80)
        self.assertEqual(dry.label, "Not healthy")
        self.assertIn("Dry, 18%", dry.render())

        weak = final_decision("Healthy", 0.40, "Adequate", 50, 0.80)
        self.assertEqual(weak.label, "Not healthy")
        self.assertEqual(weak.leaf_class, "Uncertain")

        wilt = final_decision("Wilting", 0.99, "Wet", 90, 0.80)
        self.assertEqual(wilt.label, "Not healthy")
        self.assertEqual(wilt.leaf_class, "Wilting")

    def test_calibration_direction(self):
        self.assertAlmostEqual(raw_to_percent(2000, {"dry_raw": 3000, "wet_raw": 1000}), 50.0)
        self.assertAlmostEqual(raw_to_percent(1000, {"dry_raw": 1000, "wet_raw": 3000}), 0.0)
        self.assertAlmostEqual(raw_to_percent(3000, {"dry_raw": 1000, "wet_raw": 3000}), 100.0)


class MoistureTests(unittest.TestCase):
    def test_logistic_separates_dry_and_wet(self):
        samples = []
        for percent, label in (
            (10, "Dry"),
            (12, "Dry"),
            (15, "Dry"),
            (40, "Adequate"),
            (45, "Adequate"),
            (50, "Adequate"),
            (80, "Wet"),
            (85, "Wet"),
            (90, "Wet"),
        ):
            samples.append(
                {"percent": percent, "delta": 0.0, "air_temp_c": 0.0, "air_humidity_pct": 0.0, "label": label}
            )
        model = fit_moisture(samples)
        self.assertEqual(model["kind"], "logistic")
        dry, _ = predict_moisture(model, 11)
        wet, _ = predict_moisture(model, 88)
        self.assertEqual(dry, "Dry")
        self.assertEqual(wet, "Wet")


class DashboardTests(unittest.TestCase):
    def test_status_and_keyboard_override(self):
        with tempfile.TemporaryDirectory(prefix="plant-health-dashboard-") as directory:
            home = Path(directory)
            app = create_app(home)
            client = app.test_client()
            status = client.get("/api/status")
            self.assertEqual(status.status_code, 200)
            self.assertEqual(status.get_json()["state"], "UNKNOWN")
            override = client.post(
                "/api/override",
                json={"state": "HEALTHY", "duration_seconds": 30},
            )
            self.assertEqual(override.status_code, 200)
            self.assertEqual(override.get_json()["state"], "HEALTHY")

    def test_dashboard_sends_override_to_runtime_and_rejects_long_duration(self):
        calls = []
        with tempfile.TemporaryDirectory(prefix="plant-health-dashboard-") as directory:
            app = create_app(Path(directory), on_override=lambda state, duration: calls.append((state, duration)))
            client = app.test_client()
            response = client.post(
                "/api/override",
                json={"state": "NEEDS_ATTENTION", "duration_seconds": 30},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(calls, [("NEEDS_ATTENTION", 30)])
            rejected = client.post(
                "/api/override",
                json={"state": "HEALTHY", "duration_seconds": 31},
            )
            self.assertEqual(rejected.status_code, 400)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="plant-health-"))

    def tearDown(self):
        shutil.rmtree(self.home)

    def _collect_set(self):
        colors = {
            "Damaged": (120, 40, 40),
            "Healthy": (40, 140, 40),
            "Wilting": (150, 140, 40),
            "Yellowing": (220, 200, 40),
        }
        moisture = {"Damaged": "Dry", "Healthy": "Adequate", "Wilting": "Dry", "Yellowing": "Wet"}
        raw = {"Dry": 26000, "Adequate": 18000, "Wet": 10000}
        for index in range(3):
            for label, color in colors.items():
                kind = moisture[label]
                collect_sample(
                    self.home,
                    leaf_label=label,
                    moisture_label=kind,
                    image=_image(color),
                    raw=raw[kind] + index,
                    air_temp_c=20,
                    air_humidity_pct=40,
                )

    def test_dry_then_wet_fills_both_percents(self):
        dry = collect_sample(self.home, moisture_label="Dry", raw=26000)
        self.assertIsNone(dry["moisture_pct"])
        first_row = read_moisture_rows(self.home)[0]
        self.assertEqual(first_row["moisture_pct"], "")
        self.assertEqual(first_row["moisture_raw_unit"], "PCF8591-counts")
        self.assertEqual(first_row["moisture_pct_unit"], "%")
        self.assertIn("OUT_OF_RANGE_MOISTURE", first_row["quality_flags"])
        self.assertTrue(first_row["device_id"])
        self.assertTrue(first_row["session_id"])
        wet = collect_sample(self.home, moisture_label="Wet", raw=10000)
        self.assertAlmostEqual(wet["moisture_pct"], 100.0, places=3)
        rows = read_moisture_rows(self.home)
        self.assertEqual(rows[0]["moisture_pct"], "0.0000")
        self.assertEqual(rows[1]["moisture_pct"], "100.0000")

    def test_collect_train_test_and_live(self):
        self._collect_set()
        images = list_leaf_images(self.home)
        self.assertEqual(len(images), 12)
        train_project(self.home, epochs=1, pretrained=False)
        first_split = dict(load_split(self.home)["leaf"])
        test_paths = [path for path, part in first_split.items() if part == "test"]
        self.assertTrue(test_paths)
        collect_sample(
            self.home,
            leaf_label="Healthy",
            moisture_label="Adequate",
            image=_image((0, 255, 0)),
            raw=18010,
        )
        update_split(self.home)
        second_split = load_split(self.home)["leaf"]
        for path in test_paths:
            self.assertEqual(second_split[path], "test")
        test_project(self.home)
        run_live(
            self.home,
            once=True,
            reader=lambda: MoistureReading(raw=18000, air_temp_c=21, air_humidity_pct=45, source="fake"),
            camera=lambda: _image((40, 140, 40)),
        )
        self.assertTrue((self.home / "data" / "live" / "log.csv").exists())
        self.assertEqual(len(list_leaf_images(self.home)), 13)
        self.assertFalse(any(path.startswith("live/") for path, _ in list_leaf_images(self.home)))


if __name__ == "__main__":
    unittest.main()
