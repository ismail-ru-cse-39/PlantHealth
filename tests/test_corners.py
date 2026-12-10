import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from plant_health.__main__ import main
from plant_health.collect import collect_sample
from plant_health.commands import test_project, train_project
from plant_health.data_layout import (
    append_moisture_row,
    data_file,
    list_leaf_images,
    load_calibration,
    load_split,
    moisture_samples,
    raw_to_percent,
    read_moisture_rows,
    save_split,
    update_split,
)
from plant_health.decide import final_decision
from plant_health.moisture_model import fit_moisture, predict_moisture
from plant_health.sensors import SensorError, _read_ads1115_once, read_moisture


def _image(color=(10, 120, 10)):
    return Image.new("RGB", (32, 32), color)


class CornerTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="plant-corners-"))
        self._old_home = os.environ.get("PLANT_HEALTH_HOME")
        os.environ["PLANT_HEALTH_HOME"] = str(self.home)

    def tearDown(self):
        if self._old_home is None:
            os.environ.pop("PLANT_HEALTH_HOME", None)
        else:
            os.environ["PLANT_HEALTH_HOME"] = self._old_home
        shutil.rmtree(self.home)

    def test_decision_and_threshold_boundaries(self):
        self.assertEqual(final_decision("Healthy", 0.80, "Adequate", 40, 0.80).label, "Healthy")
        weak = final_decision("Healthy", 0.799, "Adequate", 40, 0.80)
        self.assertEqual(weak.label, "Not healthy")
        self.assertEqual(weak.leaf_class, "Uncertain")
        self.assertIn("Moisture: Unknown", final_decision("Healthy", 0.9, "Unknown", None, 0.5).render())
        bounds = {"kind": "thresholds", "dry_below": 30.0, "wet_above": 70.0}
        self.assertEqual(predict_moisture(bounds, 30)[0], "Adequate")
        self.assertEqual(predict_moisture(bounds, 70)[0], "Adequate")
        self.assertEqual(predict_moisture(bounds, 29.9)[0], "Dry")
        self.assertEqual(predict_moisture(bounds, 70.1)[0], "Wet")
        calibration = {"dry_raw": 26000, "wet_raw": 10000}
        self.assertEqual(raw_to_percent(0, calibration), 100.0)
        self.assertEqual(raw_to_percent(40000, calibration), 0.0)
        self.assertIsNone(raw_to_percent(100, {"dry_raw": 50, "wet_raw": 50}))

    def test_labels_paths_and_calibration_order(self):
        saved = collect_sample(self.home, leaf_label=" healthy ", moisture_label=" Adequate ", image=_image(), raw=18000)
        self.assertEqual(saved["leaf_label"], "Healthy")
        self.assertTrue((self.home / "data" / "leaf" / "Healthy").glob("*.jpg"))
        with self.assertRaises(ValueError):
            collect_sample(self.home, leaf_label="sick", image=_image())
        with self.assertRaises(ValueError):
            collect_sample(self.home)
        with self.assertRaises(ValueError):
            data_file(self.home, "../../etc/passwd")
        self.assertEqual(main(["collect", "--leaf", "nope"]), 1)

        collect_sample(self.home, moisture_label=" Dry", raw=26000)
        collect_sample(self.home, moisture_label="Wet", raw=10000)
        rows = read_moisture_rows(self.home)
        adequate = [row for row in rows if row["moisture_label"] == "Adequate"]
        self.assertEqual(adequate[0]["moisture_pct"], "50.0000")
        self.assertIsNotNone(load_calibration(self.home))

    def test_identical_calibration_is_rejected(self):
        collect_sample(self.home, moisture_label="Dry", raw=100)
        with self.assertRaises(ValueError):
            collect_sample(self.home, moisture_label="Wet", raw=100)
        self.assertIsNone(load_calibration(self.home))

    def test_bad_manual_rows_and_duplicate_ids(self):
        append_moisture_row(
            self.home,
            {"id": "same", "timestamp": "1", "image": "", "moisture_raw": "abc", "moisture_pct": "", "air_temp_c": "", "air_humidity_pct": "", "leaf_label": "", "moisture_label": "Dry"},
        )
        with self.assertRaises(ValueError):
            moisture_samples(self.home, read_moisture_rows(self.home), None)
        readings = self.home / "data" / "moisture" / "readings.csv"
        readings.write_text(
            "id,timestamp,image,moisture_raw,moisture_pct,air_temp_c,air_humidity_pct,leaf_label,moisture_label\n"
            "same,1,,10,10,,,,Dry\n"
            "same,2,,20,20,,,,Wet\n"
        )
        rows = read_moisture_rows(self.home)
        samples = moisture_samples(self.home, rows, None)
        self.assertEqual([sample["id"] for sample in samples], ["same", "same-2"])
        update_split(self.home)
        self.assertIn("same-2", load_split(self.home)["moisture"])

    def test_unknown_folder_png_and_corrupt_image(self):
        notes = self.home / "data" / "leaf" / "notes"
        notes.mkdir(parents=True)
        Image.new("RGB", (8, 8)).save(notes / "a.jpg")
        with self.assertRaises(ValueError):
            list_leaf_images(self.home)
        shutil.rmtree(notes)
        healthy = self.home / "data" / "leaf" / "Healthy"
        healthy.mkdir(parents=True)
        Image.new("RGB", (8, 8), (0, 255, 0)).save(healthy / "manual.png")
        self.assertEqual(list_leaf_images(self.home), [("leaf/Healthy/manual.png", "Healthy")])
        (healthy / "bad.jpg").write_bytes(b"this is not a photograph")
        with self.assertRaises(ValueError):
            train_project(self.home, epochs=1, pretrained=False)

    def test_empty_and_single_image_then_missing_pair(self):
        train_project(self.home, epochs=1, pretrained=False)
        self.assertTrue((self.home / "models" / "moisture_model.json").exists())
        self.assertFalse((self.home / "models" / "leaf_mobilenetv2.pt").exists())
        collect_sample(self.home, leaf_label="Healthy", moisture_label="Adequate", image=_image(), raw=18000)
        collect_sample(self.home, moisture_label="Dry", raw=26000)
        collect_sample(self.home, moisture_label="Wet", raw=10000)
        train_project(self.home, epochs=1, pretrained=False)
        model = fit_moisture([])
        self.assertEqual(model["kind"], "thresholds")
        broken = dict(model)
        broken["kind"] = "logistic"
        broken["classes"] = ["Dry"]
        broken["mean"] = [0, 0, 0, 0]
        broken["std"] = [0, 0, 0, 0]
        broken["weights"] = [[0, 0, 0, 0]]
        broken["bias"] = [0]
        self.assertEqual(predict_moisture(broken, 10)[0], "Dry")
        append_moisture_row(
            self.home,
            {
                "id": "gone",
                "timestamp": "9",
                "image": "leaf/Healthy/missing.jpg",
                "moisture_raw": "18000",
                "moisture_pct": "",
                "air_temp_c": "",
                "air_humidity_pct": "",
                "leaf_label": "Healthy",
                "moisture_label": "Adequate",
            },
        )
        update_split(self.home)
        split = load_split(self.home)
        split["moisture"]["gone"] = "test"
        save_split(self.home, split)
        test_project(self.home)


class FakeBus:
    def __init__(self, config_bytes, conversion_bytes):
        self.config_bytes = config_bytes
        self.conversion_bytes = conversion_bytes
        self.closed = False

    def write_i2c_block_data(self, address, register, data):
        self.address = address
        self.register = register
        self.data = data

    def read_i2c_block_data(self, address, register, length):
        if register == 0x01:
            return self.config_bytes
        return self.conversion_bytes

    def close(self):
        self.closed = True


class SensorSelectionTests(unittest.TestCase):
    def test_pcf8591_response_is_not_accepted_as_ads1115(self):
        bus = FakeBus([0x12, 0x34], [0x00, 0x64])
        import plant_health.sensors as sensors

        original = sensors._open_i2c
        sensors._open_i2c = lambda bus_number: bus
        try:
            with self.assertRaises(OSError):
                _read_ads1115_once()
        finally:
            sensors._open_i2c = original
        self.assertTrue(bus.closed)

    def test_verified_ads1115_returns_signed_sample(self):
        bus = FakeBus([0xC3, 0x83], [0xFF, 0x00])
        import plant_health.sensors as sensors

        original = sensors._open_i2c
        sensors._open_i2c = lambda bus_number: bus
        try:
            self.assertEqual(_read_ads1115_once(), -256)
        finally:
            sensors._open_i2c = original

    def test_pcf8591_is_read_when_ads1115_check_fails(self):
        import plant_health.sensors as sensors

        calls = []

        def ads():
            calls.append("ADS1115")
            raise OSError("address 0x48 is not an ADS1115")

        def pcf():
            calls.append("PCF8591")
            return 140

        def mcp():
            calls.append("MCP3008")
            raise OSError("no SPI device")

        originals = (sensors._read_ads1115_once, sensors._read_pcf8591_once, sensors._read_mcp3008_once, sensors._environment)
        sensors._read_ads1115_once = ads
        sensors._read_pcf8591_once = pcf
        sensors._read_mcp3008_once = mcp
        sensors._environment = lambda: (None, None)
        try:
            reading = read_moisture()
        finally:
            (
                sensors._read_ads1115_once,
                sensors._read_pcf8591_once,
                sensors._read_mcp3008_once,
                sensors._environment,
            ) = originals
        self.assertEqual(calls, ["ADS1115", *["PCF8591"] * 8])
        self.assertEqual(reading.source, "PCF8591")
        self.assertEqual(reading.raw, 140)

    def test_missing_boards_name_all_three(self):
        import plant_health.sensors as sensors

        def fail(name):
            def _fail():
                raise OSError(name)
            return _fail

        originals = (sensors._read_ads1115_once, sensors._read_pcf8591_once, sensors._read_mcp3008_once)
        sensors._read_ads1115_once = fail("ads")
        sensors._read_pcf8591_once = fail("pcf")
        sensors._read_mcp3008_once = fail("mcp")
        try:
            with self.assertRaises(SensorError) as caught:
                read_moisture()
        finally:
            sensors._read_ads1115_once, sensors._read_pcf8591_once, sensors._read_mcp3008_once = originals
        message = str(caught.exception)
        self.assertIn("PCF8591", message)
        self.assertIn("ADS1115", message)
        self.assertIn("MCP3008", message)


if __name__ == "__main__":
    unittest.main()
