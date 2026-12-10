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


def _read_ads1115_once(bus_number: int = 1, address: int = 0x48) -> int:
    # Start one conversion on AIN0, ±4.096 V, 128 samples per second.
    # A PCF8591 uses the same address, so the config register must match
    # before this result is trusted.
    config = 0xC383
    bus = _open_i2c(bus_number)
    try:
        bus.write_i2c_block_data(address, 0x01, [(config >> 8) & 0xFF, config & 0xFF])
        time.sleep(0.02)
        check = bus.read_i2c_block_data(address, 0x01, 2)
        seen = (check[0] << 8) | check[1]
        if (seen & 0x7FFF) != (config & 0x7FFF):
            raise OSError(f"address {address:#x} is not an ADS1115")
        data = bus.read_i2c_block_data(address, 0x00, 2)
    finally:
        bus.close()
    value = (data[0] << 8) | data[1]
    if value & 0x8000:
        value -= 0x10000
    return value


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


def _read_mcp3008_once(channel: int = 0, bus: int = 0, device: int = 0) -> int:
    import spidev

    spi = spidev.SpiDev()
    spi.open(bus, device)
    spi.max_speed_hz = 1350000
    try:
        response = spi.xfer2([1, (8 + channel) << 4, 0])
    finally:
        spi.close()
    return ((response[1] & 3) << 8) | response[2]


def _environment() -> tuple[float | None, float | None]:
    try:
        from sense_hat import SenseHat
    except Exception:
        return None, None
    hat = SenseHat()
    return float(hat.get_temperature()), float(hat.get_humidity())


def read_moisture() -> MoistureReading:
    errors = []
    raw = None
    source = ""
    try:
        raw = _average(_read_ads1115_once)
        source = "ADS1115"
    except Exception as exc:
        errors.append(f"ADS1115: {exc}")
    if raw is None:
        try:
            raw = _average(_read_pcf8591_once)
            source = "PCF8591"
        except Exception as exc:
            errors.append(f"PCF8591: {exc}")
    if raw is None:
        try:
            raw = _average(_read_mcp3008_once)
            source = "MCP3008"
        except Exception as exc:
            errors.append(f"MCP3008: {exc}")
    if raw is None:
        detail = " ".join(errors)
        raise SensorError(
            "The moisture sensor is not available. Connect a capacitive probe "
            "through a PCF8591 or an ADS1115 on I2C, or an MCP3008 on SPI, and turn that bus on "
            f"in Raspberry Pi settings. {detail}"
        )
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
