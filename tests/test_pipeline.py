from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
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
    update_split,
)
from plant_health.decide import final_decision
from plant_health.live import run_live
from plant_health.moisture_model import fit_moisture, predict_moisture
from plant_health.sensors import MoistureReading


def _image(color):
    return Image.new("RGB", (32, 32), color)


class DecisionTests(unittest.TestCase):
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
        self.assertEqual(read_moisture_rows(self.home)[0]["moisture_pct"], "")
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
