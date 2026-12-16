# Two-Raspberry-Pi deployment guide

## Current deployment status

The repository now has separate `sense` and `decide` runtime commands and a Mosquitto TLS/ACL example. The end-to-end software has **not** been run on the team's physical Pis or tested against a real broker. The guide provides deployment steps, not proof of hardware success.

- Runtime names identify each node's job: `sense` acquires and publishes soil data; `decide` consumes it and runs inference. “Pi A” and “Pi B” below identify the physical boards from the project design.
- `./run.sh sense` reads and locally records soil telemetry, publishes raw and derived messages, buffers up to 100 messages, and displays local moisture/offline status on the Sense HAT.
- `./run.sh decide` subscribes to derived telemetry, runs moisture and leaf inference, applies the state engine, saves photographs/logs locally, and starts the dashboard.
- Dashboard overrides publish a validated command to Pi A. The dashboard has no login and must remain loopback-only; use an SSH tunnel to view it remotely.
- LED output is implemented as a Sense HAT colour fill. Joystick control and remote dashboard authentication are not implemented.

The `live` command remains the older single-Pi prototype; use `sense` and `decide` for the split runtime.

## Intended code and hardware placement

| Device | Hardware and responsibility | Code/data intended to run there |
| --- | --- | --- |
| **Sense node (physical Pi A)** | Sense HAT, PCF8591 at `0x48` on I2C bus 1, soil probe on AIN0. Sample, timestamp, locally buffer, and publish soil telemetry; show local moisture and offline status. | Same repository checkout, running `./run.sh sense`. Uses `plant_health/mqtt_nodes.py`, `mqtt_client.py`, `mqtt_link.py`, `mqtt_security.py`, `sensors.py`, and the calibration file. Does not load the leaf model or require Torch. |
| **Decide node (physical Pi B)** | Camera on CSI, Sense HAT, Mosquitto broker, inference, state engine, dashboard and local storage. Keep all photographs on this node. | Same repository checkout, running `./run.sh decide`. Uses `mqtt_nodes.py`, `leaf_model.py`, `moisture_model.py`, `decide.py`, `dashboard.py`, and `mqtt_security.py`, plus both model files and calibration. |

Both Pis should be on the same private LAN with stable hostnames or reserved addresses. Record their model, OS version, hostname, IP address, Python version, and package versions in `evidence/R1/` before deployment. Do not put credentials, private keys, or personal data in Git.

## 1. Prepare the Pis and hardware

On each Pi, record its platform details:

```bash
hostname
hostname -I
cat /etc/os-release
python3 --version
```

Wire Pi A with the probe and PCF8591 powered from 3.3 V. Connect probe output to AIN0; connect SDA/SCL to the Pi I2C pins. The Sense HAT may require a stacking header to clear the converter.

On Pi A, install sensor support, enable I2C, and reboot:

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip python3-smbus python3-pil i2c-tools
sudo raspi-config nonint do_i2c 0
sudo reboot
```

After reboot, check the bus and converter:

```bash
ls /dev/i2c-1
i2cdetect -y 1
```

The scan should show address `48`. Save the command output and a wiring photograph in `evidence/R2/`.

Connect the camera to Pi B's CSI socket with the Pi powered off. On Pi B:

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip python3-picamera2 python3-smbus i2c-tools
sudo raspi-config nonint do_i2c 0
sudo reboot
```

After reboot, confirm the camera:

```bash
rpicam-still -o /tmp/plant-health-camera-check.jpg
```

Inspect the photo and save a hardware-check record in `evidence/R2/`. Do not commit the photo if it contains people or location metadata.

## 2. Install the application on both Pis

Clone the repository on both devices:

```bash
git clone https://github.com/ismail-ru-cse-39/PlantHealth.git
cd PlantHealth
```

If already cloned, update both Pis to the same reviewed commit. Create the virtual environment on Pi A, then let its role-specific launcher install only the MQTT dependency:

```bash
python3 -m venv --system-site-packages .venv
./.venv/bin/python -m pip install -r requirements-sense.txt
```

The sense launcher uses `requirements-sense.txt`; apt-provided Pillow and SMBus remain available through `--system-site-packages`. The full `requirements.txt` contains PyTorch and should be installed only on the decide node, where image inference belongs.

On Pi B, install the full project requirements:

```bash
sudo apt install -y python3-venv python3-pip python3-picamera2 python3-smbus python3-pil i2c-tools
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c "import torch, torchvision, PIL, numpy; print('ML dependencies OK')"
```

Check that the required model and calibration files are present:

```bash
ls -lh models/leaf_mobilenetv2.pt models/moisture_model.json data/moisture/calibration.json
```

The current deployment data/model files are:

- `models/leaf_mobilenetv2.pt` — leaf classifier.
- `models/moisture_model.json` — moisture classifier.
- `data/moisture/calibration.json` — raw sensor-to-percent calibration.

Do not retrain on Pi B as part of deployment. Preserve the existing test split and report its results separately.

Keep `data/moisture/calibration.json` identical on both nodes. The trained model files are required only on the decide node.

## 3. Provision TLS certificates and configure Mosquitto

For a quick private-LAN setup, Pi B creates a small local CA and signs the broker and client certificates. This is self-managed TLS, not an organization-approved CA; use it only if that is acceptable for your project. Keep the CA private key on Pi B, root-only, and out of the repository. Generate client private keys on their respective Pis; only the Pi A CSR and the public CA/certificates are transferred.

### Pi B — local CA, broker, and decide certificates (do this first)

Replace `pi-b.local` with Pi B's stable DNS hostname. Use exactly this name for `PLANT_HEALTH_MQTT_HOST` on both Pis.

Run on Pi B as the account that will run `./run.sh decide`:

```bash
sudo apt update
sudo apt install -y mosquitto mosquitto-clients

BROKER_DNS=pi-b.local
RUNTIME_USER="$(id -un)"
RUNTIME_GROUP="$(id -gn)"

sudo install -d -o root -g root -m 700 /root/plant-health-ca
sudo sh -c 'umask 077; openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out /root/plant-health-ca/ca.key'
sudo openssl req -x509 -new \
  -key /root/plant-health-ca/ca.key \
  -sha256 -days 3650 \
  -out /root/plant-health-ca/ca.crt \
  -subj "/CN=PlantHealth Local CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign"

sudo install -d -o root -g mosquitto -m 750 /etc/mosquitto/certs
sudo install -d -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 700 /etc/plant-health/certs
sudo sh -c 'umask 077; openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out /etc/mosquitto/certs/broker.key'
sudo openssl req -new \
  -key /etc/mosquitto/certs/broker.key \
  -out /tmp/broker.csr \
  -subj "/CN=$BROKER_DNS" \
  -addext "subjectAltName=DNS:$BROKER_DNS" \
  -addext "extendedKeyUsage=serverAuth"
sudo openssl x509 -req \
  -in /tmp/broker.csr \
  -CA /root/plant-health-ca/ca.crt \
  -CAkey /root/plant-health-ca/ca.key \
  -CAcreateserial \
  -out /tmp/broker.crt \
  -days 825 -sha256 -copy_extensions copy

umask 077
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 \
  -out /etc/plant-health/certs/decide.key
openssl req -new \
  -key /etc/plant-health/certs/decide.key \
  -out /tmp/decide.csr \
  -subj "/CN=decide" \
  -addext "extendedKeyUsage=clientAuth"
sudo openssl x509 -req \
  -in /tmp/decide.csr \
  -CA /root/plant-health-ca/ca.crt \
  -CAkey /root/plant-health-ca/ca.key \
  -CAcreateserial \
  -out /tmp/decide.crt \
  -days 825 -sha256 -copy_extensions copy

sudo install -o root -g mosquitto -m 644 /root/plant-health-ca/ca.crt /etc/mosquitto/certs/ca.crt
sudo install -o root -g mosquitto -m 644 /tmp/broker.crt /etc/mosquitto/certs/broker.crt
sudo chown root:mosquitto /etc/mosquitto/certs/broker.key
sudo chmod 640 /etc/mosquitto/certs/broker.key
sudo install -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 644 /root/plant-health-ca/ca.crt /etc/plant-health/certs/ca.crt
sudo install -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 644 /tmp/decide.crt /etc/plant-health/certs/decide.crt
chmod 600 /etc/plant-health/certs/decide.key

sudo openssl x509 -in /etc/mosquitto/certs/broker.crt -noout -checkhost "$BROKER_DNS"
sudo openssl verify -purpose sslserver \
  -CAfile /etc/mosquitto/certs/ca.crt /etc/mosquitto/certs/broker.crt
openssl verify -purpose sslclient \
  -CAfile /etc/plant-health/certs/ca.crt /etc/plant-health/certs/decide.crt
```

### Pi A — sense client certificate

Run on Pi A as the account that will run `./run.sh sense`. `PI_B_USER` is Pi B's Linux login username; `PI_B_HOST` is a name or IP address reachable from Pi A. If the hostname does not resolve, use Pi B's LAN IP for this SSH file transfer.

```bash
RUNTIME_USER="$(id -un)"
RUNTIME_GROUP="$(id -gn)"
sudo install -d -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 700 /etc/plant-health/certs

umask 077
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 \
  -out /etc/plant-health/certs/sense.key
openssl req -new \
  -key /etc/plant-health/certs/sense.key \
  -out /tmp/sense.csr \
  -subj "/CN=sense" \
  -addext "extendedKeyUsage=clientAuth"

PI_B_USER=pi
PI_B_HOST=192.168.1.50
scp /tmp/sense.csr "$PI_B_USER@$PI_B_HOST:/tmp/sense.csr"
```

After Pi B receives `/tmp/sense.csr`, run these commands on Pi B. Then replace `pi` and `192.168.1.51` with Pi A's SSH username and LAN IP to send back only the public certificate and CA certificate:

```bash
sudo openssl x509 -req \
  -in /tmp/sense.csr \
  -CA /root/plant-health-ca/ca.crt \
  -CAkey /root/plant-health-ca/ca.key \
  -CAcreateserial \
  -out /tmp/sense.crt \
  -days 825 -sha256 -copy_extensions copy
sudo install -m 644 /root/plant-health-ca/ca.crt /tmp/plant-health-ca.crt
sudo install -m 644 /tmp/sense.crt /tmp/sense-public.crt

PI_A_USER=pi
PI_A_HOST=192.168.1.51
scp /tmp/sense-public.crt /tmp/plant-health-ca.crt "$PI_A_USER@$PI_A_HOST:/tmp/"
```

After Pi A receives the two files, install and verify them:

```bash
RUNTIME_USER="$(id -un)"
RUNTIME_GROUP="$(id -gn)"
install -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 644 \
  /tmp/plant-health-ca.crt /etc/plant-health/certs/ca.crt
install -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 644 \
  /tmp/sense.crt /etc/plant-health/certs/sense.crt
chmod 600 /etc/plant-health/certs/sense.key
openssl verify -purpose sslclient \
  -CAfile /etc/plant-health/certs/ca.crt /etc/plant-health/certs/sense.crt
```

The private keys stay on their respective Pis. The CA private key stays at `/root/plant-health-ca/ca.key` on Pi B; never copy it to Pi A or the repository. Required application paths are `/etc/mosquitto/certs/{ca.crt,broker.crt,broker.key}` on Pi B, `/etc/plant-health/certs/{ca.crt,decide.crt,decide.key}` on Pi B, and `/etc/plant-health/certs/{ca.crt,sense.crt,sense.key}` on Pi A.

The IP addresses above are examples for SSH file transfer; replace them with each Pi's actual LAN IP. For MQTT, `PLANT_HEALTH_MQTT_HOST` must still match the DNS SAN in `broker.crt`. If that name (for example, `pi-b.local`) does not resolve on the Pis, reserve Pi B's IP in the router and add a matching hosts entry on both Pis, replacing the example IP:

```bash
echo "192.168.1.50 pi-b.local" | sudo tee -a /etc/hosts
getent hosts pi-b.local
```

### Configure Mosquitto on Pi B

Keep all private keys and password files out of the repository. The broker config expects `/etc/mosquitto/certs/ca.crt`, `broker.crt`, and `broker.key`.

Create unique broker passwords interactively (do not put them in command arguments):

```bash
sudo mosquitto_passwd -c /etc/mosquitto/passwd sense
sudo mosquitto_passwd /etc/mosquitto/passwd decide
```

Install the provided broker and ACL examples:

```bash
sudo install -o root -g mosquitto -m 640 deploy/mosquitto/acl.example /etc/mosquitto/acl
sudo install -o root -g root -m 644 deploy/mosquitto/mosquitto.conf.example /etc/mosquitto/conf.d/plant-health.conf
sudo chown root:mosquitto /etc/mosquitto/passwd
sudo chmod 640 /etc/mosquitto/passwd
sudo systemctl restart mosquitto
sudo systemctl --no-pager status mosquitto
```

Confirm the broker starts cleanly before launching either application. The ACL grants Pi A write access only to `plant/sense/#` and read access only to `plant/decide/command`; Pi B can read `plant/sense/#` and write `plant/decide/#`.

## 4. Configure each node's runtime environment

Create a root-owned or service-user-owned environment file on each Pi with permissions `600`. Do not commit it. The variable names and certificate paths are:

| Variable | Pi A value | Pi B value |
| --- | --- | --- |
| `PLANT_HEALTH_DEVICE_ID` | `sense` | `decide` |
| `PLANT_HEALTH_MQTT_HOST` | Pi B's LAN hostname | Same Pi B LAN hostname (must match broker certificate SAN) |
| `PLANT_HEALTH_MQTT_PORT` | `8883` | `8883` |
| `PLANT_HEALTH_MQTT_USERNAME` | `sense` | `decide` |
| `PLANT_HEALTH_MQTT_PASSWORD` | Pi A's unique password | Pi B's unique password |
| `PLANT_HEALTH_MQTT_CA` | `/etc/plant-health/certs/ca.crt` | `/etc/plant-health/certs/ca.crt` |
| `PLANT_HEALTH_MQTT_CERT` | `/etc/plant-health/certs/sense.crt` | `/etc/plant-health/certs/decide.crt` |
| `PLANT_HEALTH_MQTT_KEY` | `/etc/plant-health/certs/sense.key` | `/etc/plant-health/certs/decide.key` |

Create the environment files from the safe templates in the repository. Run these commands on each Pi from the repository root, as the same user that will run the application:

On Pi A:

```bash
RUNTIME_USER="$(id -un)"
RUNTIME_GROUP="$(id -gn)"
sudo install -d -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 700 /etc/plant-health
sudo install -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 600 \
  deploy/env/sense.env.example /etc/plant-health/sense.env
nano /etc/plant-health/sense.env
```

On Pi B:

```bash
RUNTIME_USER="$(id -un)"
RUNTIME_GROUP="$(id -gn)"
sudo install -d -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 700 /etc/plant-health
sudo install -o "$RUNTIME_USER" -g "$RUNTIME_GROUP" -m 600 \
  deploy/env/decide.env.example /etc/plant-health/decide.env
nano /etc/plant-health/decide.env
```

In each file, replace the password placeholder with that node's exact password from `mosquitto_passwd`; replace `pi-b.local` with the exact broker DNS SAN if yours differs. Keep the password inside single quotes. Do not copy real passwords into the repository or commit either `/etc/plant-health/*.env` file. Pi B also needs `PLANT_HEALTH_SENSE_DEVICE_ID=sense` so it accepts the expected sender. Synchronize both Pi clocks to the same local time source before starting: message timestamps drive the 15-second freshness check. The current code does not configure Pi B as an offline time server automatically.

Load the environment file in each terminal session before starting its node:

```bash
set -a
. /etc/plant-health/sense.env
set +a
./run.sh sense
```

On Pi B, use `/etc/plant-health/decide.env` and start:

```bash
set -a
. /etc/plant-health/decide.env
set +a
./run.sh decide
```

Leave both processes running. `Ctrl-C` stops the foreground process. The Pi B dashboard binds to loopback by default. To view it from another computer, use an SSH tunnel rather than exposing the unauthenticated Flask server:

```bash
ssh -L 5000:127.0.0.1:5000 <user>@<decide-hostname>
```

Then open `http://127.0.0.1:5000` on that computer.

## 5. Verify the software and live link

Run the saved-model test on Pi B before starting the services:

```bash
./run.sh test
```

Save the complete output and software versions in `evidence/R6/`. This checks the repository's held-out data; it does not prove that the Pi camera or the two-Pi link works.

With both processes running, confirm Pi A publishes and Pi B logs accepted readings. The runtime contract is:

| Topic | Direction | QoS |
| --- | --- | --- |
| `plant/sense/telemetry/raw` | Pi A → Pi B | 0 |
| `plant/sense/telemetry/features` | Pi A → Pi B | 1 |
| `plant/sense/status` | Pi A → Pi B | 1 |
| `plant/decide/status` | Pi B → broker (dashboard reads local state) | 1 |
| `plant/decide/command` | Pi B → Pi A | 1 |

Pi A uses its own certificate and credentials; Pi B uses a separate identity. Pi A queues at most 100 unsent messages; replayed payloads retain their original timestamp and are marked `buffered`, which Pi B discards for freshness.

Before calling the runtime complete, exercise these cases with recorded evidence:

1. Both Pis connected: Pi A publishes timestamped readings, Pi B receives them, and Pi B's camera inference and dashboard update.
2. Broker/network interruption: Pi A indicates offline and retains at most 100 messages; reconnection replays original timestamps marked `buffered`, which Pi B does not treat as fresh.
3. Missing/stale moisture or leaf results: Pi B reports `UNKNOWN`; stable changes observe three-reading hysteresis.
4. Override: dashboard/joystick command changes state for 30 seconds, then automatic evaluation resumes.
5. Security: anonymous, wrong-credential, invalid-certificate, unauthorized-topic, and malformed-command attempts are rejected.
6. Local-only operation: with internet disconnected, both Pis continue using preinstalled packages and model files.

## 6. Deployment completion checklist

- [ ] Record Pi hardware/OS and save sensor/camera evidence.
- [ ] Confirm Mosquitto TLS, credentials and ACL behavior on the actual Pis.
- [ ] Verify raw and feature telemetry, freshness, sequence handling and replay rejection across the two devices.
- [ ] Verify inference, state changes, dashboard, Sense HAT output, and override expiry on hardware.
- [ ] Test disconnect/reconnect, unauthorized clients, invalid certificates, malformed commands, and offline operation; save raw evidence under the matching `evidence/R<n>/` folders.
- [ ] Implement and test joystick input and dashboard authentication before treating the interface as complete.
- [ ] Update `PROJECT_PLAN.md` only from observed results; mark an item `[x]` only after it works on the Pis and its evidence file exists.
