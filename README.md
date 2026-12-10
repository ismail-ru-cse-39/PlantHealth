# Plant health

A Raspberry Pi reads one leaf photograph and one soil-moisture reading, then prints **Healthy** or **Not healthy**.

The leaf model is MobileNetV2. It classifies the photograph as Damaged, Healthy, Wilting, or Yellowing. The moisture model is logistic regression. It classifies the soil as Dry, Adequate, or Wet. The on-screen result is Healthy only when both models agree that the plant is in a good state.

Author: Md Ismail Hossain. The leaf network follows the frozen-trunk setup used for the Practical Machine Learning leaf study: ImageNet weights stay fixed, and a new 4-class layer is trained on leaf photographs.

## Decision

| Leaf | Soil | Result |
| --- | --- | --- |
| Healthy, probability at or above the cutoff | Adequate | Healthy |
| Healthy, probability below the cutoff | Any | Not healthy. The leaf line shows Uncertain. |
| Wilting, Yellowing, or Damaged | Any | Not healthy |
| Any | Dry or Wet | Not healthy |

The screen prints the result, the leaf class, the leaf probability, the moisture class, and the moisture percent:

```
Not healthy
Leaf: Wilting (0.86)
Moisture: Dry, 18%
```

The cutoff is chosen on the validation photographs. It is the value from 0.50 to 0.95, in steps of 0.05, with the best F1 for the Healthy decision. When the training set has no validation photographs, the cutoff stays at 0.60. The chosen value is stored inside `models/leaf_mobilenetv2.pt`.

## Reproduce a run

| Item | Value |
| --- | --- |
| Leaf classes, fixed order | Damaged, Healthy, Wilting, Yellowing |
| Moisture classes | Dry, Adequate, Wet |
| Image size | 224×224 RGB |
| Normalisation | ImageNet mean `(0.485, 0.456, 0.406)`, standard deviation `(0.229, 0.224, 0.225)` |
| Split seed | 42 |
| Leaf training | 6 epochs, Adam, learning rate `3e-4`, weight decay `1e-4` |
| What is trained | The MobileNetV2 classifier only. The trunk stays frozen and in evaluation mode. |
| First training start | ImageNet-1K MobileNetV2 weights |
| Later training | Continues from `models/leaf_mobilenetv2.pt` |
| Moisture features | Percent, change since the previous reading, air temperature, air humidity |
| Moisture fallback | Thresholds at 30% and 70% when fewer than two classes or fewer than four labelled rows are available |
| Live leaf interval | 10 minutes, and also whenever the moisture class changes |
| Moisture poll | Every 5 seconds |

`PLANT_HEALTH_HOME` overrides the project directory. Tests use that variable so they do not write into this folder.

## Commands

From this directory:

```bash
./run.sh live
./run.sh collect --leaf Healthy --moisture Adequate
./run.sh train
./run.sh test
```

`live` is the run on the Raspberry Pi. It reads the camera and the moisture sensor. `live --once` prints one decision and stops.

`collect` stores one training sample. The class names are the only arguments. `train` and `test` then read the `data` folder. Adding photographs or CSV rows does not require a code change.

`./run.sh` creates `.venv` on the first run and installs torch, torchvision, Pillow, and numpy there. Raspberry Pi OS refuses those packages in the system Python. The virtual environment still sees Picamera2 and smbus installed with apt.

The first run on the Pi can also be done with these four commands:

```bash
sudo apt install -y python3-venv python3-pip
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m plant_health live
```

## Data contract

Anyone reusing the code can add data by hand. The files must use these names.

```
data/leaf/Damaged/
data/leaf/Healthy/
data/leaf/Wilting/
data/leaf/Yellowing/
data/moisture/readings.csv
```

Photographs may be `.jpg`, `.jpeg`, `.png`, `.bmp`, or `.webp`. A folder name is matched without regard to case, then stored as one of the four class names. A folder with another name stops training and names the expected folders. Files under `data/live/` are the deployment log. Training never reads them.

`readings.csv` columns:

| Column | Meaning |
| --- | --- |
| `id` | Sample id. A repeated id is kept, with a suffix on the later rows. |
| `timestamp` | UTC time. Used to order the moisture change. |
| `image` | Path relative to `data`, such as `leaf/Healthy/20261210_120501_123456.jpg`. |
| `moisture_raw` | Integer reading from the converter. |
| `moisture_pct` | 0–100, filled from the calibration. Blank until both a Dry and a Wet reading exist. |
| `air_temp_c` | Optional. A Sense HAT fills this. Blank becomes 0. |
| `air_humidity_pct` | Optional. A Sense HAT fills this. Blank becomes 0. |
| `leaf_label` | Damaged, Healthy, Wilting, or Yellowing. Blank when the row is moisture only. |
| `moisture_label` | Dry, Adequate, or Wet. |

A path in `image` that leaves the `data` directory is rejected. A missing photograph is skipped during the health test and reported by name. A file that is not a readable image stops training and names the file. A raw value that is not a number stops training and names the row.

### Calibration

The percent is

```
(dry_raw - reading) / (dry_raw - wet_raw) × 100
```

clipped to 0–100. `dry_raw` and `wet_raw` are the medians of the labelled Dry and Wet rows. The same formula works when a wet reading is numerically higher than a dry reading. The two medians must differ. If they are the same, calibration is refused and the previous calibration, if any, is left in place.

Collect the endpoints before the plant samples:

```bash
./run.sh collect --moisture Dry
./run.sh collect --moisture Wet
```

Dry is the probe in air. Wet is the probe tip in water, with the electronics dry. The result is `data/moisture/calibration.json`. An Adequate row collected before those two endpoints receives its percent when the calibration becomes available.

### Split

The first run writes `data/split.json`. Later runs keep every existing assignment and split only new files, with seed 42.

| New files in one class | Assignment |
| --- | --- |
| 1 | Training |
| 2 | Training and test |
| 3 or more | About 70% training, 15% validation, 15% test, with at least one validation file and one test file |

A moisture row that points at a photograph inherits that photograph’s split, so the same sample is not trained on and then reported as a test result. Rows already marked test stay out of fitting. The leaf checkpoint and the Healthy cutoff are chosen on validation. `./run.sh test` scores the test split once and does not train.

With one photograph of a class, that photograph is training data, and the test report has no score for it. Collect at least two of each class before treating the test number as evidence.

## Models

The leaf network is `torchvision` MobileNetV2. The classifier’s linear layer has four outputs, in the class order above. Training augmentation is a horizontal flip, a rotation of up to 20 degrees, and mild colour jitter. Evaluation resizes to 224×224 and applies the ImageNet normalisation. The saved file is `models/leaf_mobilenetv2.pt`.

The moisture model is `models/moisture_model.json`. It is a softmax logistic regression when at least two moisture classes and four labelled rows are available for fitting. Otherwise it uses the fallback: below 30% is Dry, above 70% is Wet, and the band between them is Adequate. Exactly 30% and exactly 70% are Adequate. Air temperature and humidity are extra features when a Sense HAT is present. They are not required.

## Deployment

On the Pi the moisture reading is updated every 5 seconds. MobileNetV2 runs about every 10 minutes, and also as soon as the moisture class changes. Between those runs the screen keeps the last leaf result. Each cycle appends one row to `data/live/log.csv` and, when a new photograph is taken, saves it under `data/live/images/`.

`live` requires the leaf checkpoint and a calibration file. Copy these three files from the training machine onto the Pi, using the same paths:

- `models/leaf_mobilenetv2.pt`
- `models/moisture_model.json`
- `data/moisture/calibration.json`

Training can be done in Colab. Upload this folder, including `data/leaf` and `data/moisture/readings.csv`. Run `./run.sh train` and `./run.sh test` there. Download the three files above. On the Pi, run `./run.sh live`. In Colab, download them with:

```python
from google.colab import files
files.download("models/leaf_mobilenetv2.pt")
files.download("models/moisture_model.json")
files.download("data/moisture/calibration.json")
```

Weights, calibration, collected photographs, the split file, and the live log are listed in `.gitignore`. The repository holds the program and the empty data layout, including the CSV header.

## Sensor wiring

The commands do not take a port number. They read fixed pins. The moisture board in this setup is a PCF8591 on the Pi’s I2C bus. The probe voltage goes to AIN0. The Pi’s own pins cannot measure that voltage. The PCF8591 does, then reports an 8-bit sample over I2C. Power the probe and the PCF8591 from 3.3 V.

| Wire | Connect to |
| --- | --- |
| Probe VCC and PCF8591 VCC | Pi pin 1 (3.3 V) |
| Probe GND, PCF8591 GND, and address pins A0, A1, A2 | Pi pin 6 (Ground) |
| PCF8591 SDA | Pi pin 3 (GPIO 2) |
| PCF8591 SCL | Pi pin 5 (GPIO 3) |
| Probe AOUT | PCF8591 AIN0 |

Address pins tied to ground select address `0x48` on I2C bus 1. Leave AIN1, AIN2, and AIN3 empty. The PCF8591 pin marked AOUT is a DAC output. Do not connect the probe to that pin, and do not connect the probe’s digital pin.

An ADS1115 is accepted on the same address only when its configuration register reads back as an ADS1115. A PCF8591 does not, so the program then reads AIN0 from the PCF8591. An MCP3008 is read only when neither I2C chip answers. It uses SPI bus 0, device CE0, and channel 0. Turn on SPI for that board.

The camera uses the CSI socket, not those pins. Shut the Pi down, insert the ribbon with the metal contacts facing the contacts inside the socket, and boot again.

Turn on I2C, reboot, and check both devices before the first collection:

```bash
sudo raspi-config
sudo apt install -y python3-venv python3-pip python3-picamera2 python3-smbus i2c-tools
i2cdetect -y 1
rpicam-still -o test.jpg
```

`i2cdetect` should show `48`. `test.jpg` should be a normal colour photograph. The still is saved through the camera’s JPEG encoder so the training image keeps its colours.

MCP3008 wiring, used only when the I2C chips do not answer:

| MCP3008 | Pi pin |
| --- | --- |
| VDD and VREF | Pin 1 (3.3 V) |
| AGND and DGND | Pin 6 (Ground) |
| DIN | Pin 19 (MOSI) |
| DOUT | Pin 21 (MISO) |
| CLK | Pin 23 (SCLK) |
| CS | Pin 24 (CE0) |
| CH0 | Probe AOUT |

## Layout

| Path | Role |
| --- | --- |
| `run.sh` | Creates `.venv`, installs torch there, then runs the command |
| `plant_health/__main__.py` | `live`, `collect`, `train`, `test` |
| `plant_health/sensors.py` | PCF8591 on I2C bus 1 address `0x48` input AIN0, after an ADS1115 config check, then MCP3008, then the camera |
| `plant_health/collect.py` | Writes one photograph and one CSV row |
| `plant_health/leaf_model.py` | MobileNetV2 training, cutoff, and prediction |
| `plant_health/moisture_model.py` | Logistic regression and the 30/70 fallback |
| `plant_health/decide.py` | The Healthy rule |
| `plant_health/live.py` | The Pi loop and `data/live/log.csv` |
| `plant_health/data_layout.py` | Folders, CSV, calibration, and the split |
| `plant_health/commands.py` | Train and test |
| `tests/test_pipeline.py` | Collection, training, test, and one live decision |
| `tests/test_corners.py` | Labels, calibration, bad files, duplicate ids, and a missing photograph |

Run the tests from this directory:

```bash
python3 tests/test_pipeline.py
python3 tests/test_corners.py
```

## Limits

The Healthy line is a rule over the two model outputs. It is not a third trained network. A learned combination would need many paired photographs and moisture readings with an agreed health label. Those pairs are not required to run the current rule.

The leaf model sees the photograph it was trained on. A new camera, light, or background can move the score. Keep the photographs already used for a reported test in the test split, and collect new ones for any further training.

One photograph of a class cannot support a test score for that class. The Healthy cutoff stays at 0.60 until a validation photograph exists.

The physical sensors were not attached during the automated tests. Those tests inject readings and images. `i2cdetect` and `rpicam-still` are the checks that the wired Pi matches this program.
