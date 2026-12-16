# Deploy the two Pis

Branch `ismail`. Pi A reads the probe and publishes. Pi B reads the camera and decides. The photograph stays on Pi B. Start the broker before either program. A program that starts while the broker is down stays offline until you start it again.

Checked result on this branch: leaf accuracy 0.948 on 420 supplied photographs. That number is not a score for these Pi cameras.

## 1. Both Pis

```bash
git clone https://github.com/ismail-ru-cse-39/PlantHealth.git
cd PlantHealth
git checkout ismail
sudo apt install -y python3-venv python3-pip python3-smbus i2c-tools
python3 -m venv --system-site-packages .venv
```

If pip reports no space on `/tmp`, follow `errorfix.txt`, then:

```bash
.venv/bin/python -m pip install -r requirements.txt
```

## 2. Pi A, the probe

Wire the PCF8591 as in the README. Enable I2C and reboot.

```bash
sudo raspi-config nonint do_i2c 0
sudo reboot
ls /dev/i2c-1
i2cdetect -y 1
```

`i2cdetect` must show `48`. Calibrate this probe. Dry is the probe in air. Wet is the tip in water, with the electronics dry.

```bash
./run.sh collect --moisture Dry
./run.sh collect --moisture Wet
```

Copy `data/moisture/calibration.json` to the same path on Pi B. The file already in git uses table medians 18 and 73. Those are not this probe. Pi B turns the raw sample into a percent with the file on Pi B.

## 3. Pi B, the camera and the broker

```bash
sudo apt install -y python3-picamera2 mosquitto mosquitto-clients
rpicam-still -o test.jpg
test -f models/leaf_mobilenetv2.pt && echo "leaf model present"
```

Create a private CA on Pi B. Do not commit the keys. The broker certificate must list every address a client will use, including `127.0.0.1` and Pi B's LAN address. The client names must be `pi-a` and `pi-b`.

```bash
sudo mkdir -p /etc/mosquitto/certs
sudo openssl req -x509 -new -nodes -days 365 -keyout /etc/mosquitto/certs/ca.key -out /etc/mosquitto/certs/ca.crt -subj "/CN=plant-ca"
sudo openssl req -new -nodes -keyout /etc/mosquitto/certs/broker.key -out /tmp/broker.csr -subj "/CN=plant-broker"
sudo openssl req -new -nodes -keyout /etc/mosquitto/certs/pi-a.key -out /tmp/pi-a.csr -subj "/CN=pi-a"
sudo openssl req -new -nodes -keyout /etc/mosquitto/certs/pi-b.key -out /tmp/pi-b.csr -subj "/CN=pi-b"
```

Write `/tmp/broker.ext` with Pi B's real LAN address:

```text
subjectAltName=IP:127.0.0.1,IP:192.168.1.20
```

```bash
sudo openssl x509 -req -in /tmp/broker.csr -CA /etc/mosquitto/certs/ca.crt -CAkey /etc/mosquitto/certs/ca.key -CAcreateserial -out /etc/mosquitto/certs/broker.crt -days 365 -extfile /tmp/broker.ext
sudo openssl x509 -req -in /tmp/pi-a.csr -CA /etc/mosquitto/certs/ca.crt -CAkey /etc/mosquitto/certs/ca.key -CAcreateserial -out /etc/mosquitto/certs/pi-a.crt -days 365
sudo openssl x509 -req -in /tmp/pi-b.csr -CA /etc/mosquitto/certs/ca.crt -CAkey /etc/mosquitto/certs/ca.key -CAcreateserial -out /etc/mosquitto/certs/pi-b.crt -days 365
mkdir -p "$HOME/plant-certs"
sudo cp /etc/mosquitto/certs/ca.crt /etc/mosquitto/certs/pi-b.crt /etc/mosquitto/certs/pi-b.key "$HOME/plant-certs/"
sudo chown "$USER" "$HOME/plant-certs"/*
```

Copy `ca.crt`, `pi-a.crt`, and `pi-a.key` to Pi A, for example into `~/plant-certs/`.

Write `/etc/mosquitto/acl` with the `user` and `topic` lines from `MOSQUITTO_ACL_TEMPLATE` in `plant_health/mqtt_security.py`. Write `/etc/mosquitto/conf.d/plant.conf`:

```text
listener 8883
cafile /etc/mosquitto/certs/ca.crt
certfile /etc/mosquitto/certs/broker.crt
keyfile /etc/mosquitto/certs/broker.key
require_certificate true
use_identity_as_username true
allow_anonymous false
acl_file /etc/mosquitto/acl
```

```bash
sudo systemctl restart mosquitto
sudo systemctl status mosquitto
```

## 4. Start

On Pi B, use the same host string that is in the broker certificate:

```bash
export PLANT_HEALTH_MQTT_HOST=127.0.0.1
export PLANT_HEALTH_MQTT_PORT=8883
export PLANT_HEALTH_MQTT_CA="$HOME/plant-certs/ca.crt"
export PLANT_HEALTH_MQTT_CERT="$HOME/plant-certs/pi-b.crt"
export PLANT_HEALTH_MQTT_KEY="$HOME/plant-certs/pi-b.key"
./run.sh decide
```

On Pi A, `PLANT_HEALTH_MQTT_HOST` is Pi B's LAN address, and the certificate files are `pi-a.crt` and `pi-a.key`. Then:

```bash
./run.sh sense
```

Pi A prints `Pi A online` and a percent. Pi B prints `HEALTHY`, `NEEDS_ATTENTION`, or `UNKNOWN`, then the leaf class and the moisture class. Three matching fresh readings are required before the state changes. A line that says `buffered` is a replay and does not count as fresh. The page on Pi B is `http://127.0.0.1:5000`.

## 5. Stop

Press Ctrl+C on each Pi. Stop the broker with `sudo systemctl stop mosquitto`.

`./run.sh live --once` reads the probe and the camera on one computer. It is not the two-Pi deployment.
