from __future__ import annotations

import time
from dataclasses import dataclass

from PIL import Image


class SensorError(RuntimeError):
    pass


@dataclass(frozen=True)
class MoistureReading:
    raw: float
    air_temp_c: float | None = None
    air_humidity_pct: float | None = None
    source: str = ""


def _average(read_once, samples: int = 8) -> float:
    values = [float(read_once()) for _ in range(samples)]
    return sum(values) / len(values)


def _open_i2c(bus_number: int):
    try:
        from smbus2 import SMBus
    except Exception:
        import smbus

        SMBus = smbus.SMBus
    return SMBus(bus_number)


def _read_pcf8591_once(bus_number: int = 1, address: int = 0x48, channel: int = 0) -> int:
    # Four single-ended inputs, DAC off. The low two bits select AIN0–AIN3.
    # The first byte after a control write is the previous conversion.
    control = channel & 0x03
    bus = _open_i2c(bus_number)
    try:
        bus.write_byte(address, control)
        time.sleep(0.01)
        bus.read_byte(address)
        value = bus.read_byte(address)
    finally:
        bus.close()
    return int(value) & 0xFF


def _environment() -> tuple[float | None, float | None]:
    # The Sense HAT package is often installed when the board is absent.
    # A missing board must leave temperature and humidity empty.
    try:
        from sense_hat import SenseHat

        hat = SenseHat()
        return float(hat.get_temperature()), float(hat.get_humidity())
    except Exception:
        return None, None


LED_COLOURS = {
    "HEALTHY": (0, 80, 0),
    "NEEDS_ATTENTION": (80, 0, 0),
    "UNKNOWN": (0, 0, 80),
    "OFFLINE": (80, 80, 0),
}


def show_led(name: str) -> None:
    try:
        from sense_hat import SenseHat

        colour = LED_COLOURS.get(name, LED_COLOURS["UNKNOWN"])
        SenseHat().clear(colour)
    except Exception:
        return


def show_letter(letter: str) -> None:
    try:
        from sense_hat import SenseHat

        SenseHat().show_letter((letter or "?")[:1].upper())
    except Exception:
        return


def read_joystick() -> str | None:
    directions = {"up": "HEALTHY", "down": "NEEDS_ATTENTION", "middle": "UNKNOWN"}
    try:
        from sense_hat import SenseHat

        for event in SenseHat().stick.get_events():
            if event.action != "pressed":
                continue
            state = directions.get(event.direction)
            if state:
                return state
    except Exception:
        return None
    return None


def read_moisture() -> MoistureReading:
    try:
        raw = _average(_read_pcf8591_once)
    except Exception as exc:
        raise SensorError(
            "The moisture sensor is not available. The probe connects to AIN0 on the PCF8591, "
            "which is read at I2C address 0x48 on /dev/i2c-1. Turn on I2C in Raspberry Pi settings and reboot. "
            f"PCF8591: {exc}"
        ) from exc
    source = "PCF8591"
    temp, humidity = _environment()
    return MoistureReading(raw=raw, air_temp_c=temp, air_humidity_pct=humidity, source=source)


def _to_rgb(array) -> Image.Image:
    import numpy as np

    values = np.asarray(array)
    if values.ndim == 2:
        return Image.fromarray(values).convert("RGB")
    if values.shape[2] == 4:
        values = values[:, :, :3]
    return Image.fromarray(values[:, :, :3]).convert("RGB")


def _capture_picamera() -> Image.Image:
    import os
    import tempfile

    from picamera2 import Picamera2

    camera = Picamera2()
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        camera.configure(camera.create_still_configuration())
        camera.start()
        time.sleep(0.8)
        camera.capture_file(path)
        image = Image.open(path).convert("RGB")
        image.load()
        return image
    finally:
        try:
            camera.stop()
        except Exception:
            pass
        try:
            camera.close()
        except Exception:
            pass
        try:
            os.remove(path)
        except OSError:
            pass


def capture_image() -> Image.Image:
    try:
        return _capture_picamera()
    except Exception as camera_error:
        try:
            import cv2
        except Exception as cv_error:
            raise SensorError(
                "The camera is not available. Connect the Raspberry Pi camera and install "
                f"Picamera2. Camera error: {camera_error}. OpenCV error: {cv_error}"
            ) from camera_error
        device = cv2.VideoCapture(0)
        try:
            if not device.isOpened():
                raise SensorError("The camera is not available on /dev/video0.")
            ok, frame = device.read()
        finally:
            device.release()
        if not ok:
            raise SensorError("The camera did not return a frame.")
        return _to_rgb(frame[:, :, ::-1])
