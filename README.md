# Plant health

A Raspberry Pi reads one leaf photograph and one soil-moisture reading, then prints **Healthy** or **Not healthy**.

MobileNetV2 classifies the leaf as Damaged, Healthy, Wilting, or Yellowing. Logistic regression classifies the soil as Dry, Adequate, or Wet. The result is Healthy only when the leaf is confidently Healthy and the soil is Adequate.

## Commands

```bash
./run.sh live
./run.sh collect --leaf Healthy --moisture Adequate
./run.sh train
./run.sh test
```

`live` is the test on the Raspberry Pi. It uses the camera and the moisture sensor. Collect writes photographs into `data/leaf/<class>/` and rows into `data/moisture/readings.csv`. Train and test read that folder. Add more files in the same places and run train and test again. The code does not change.

Collect one Dry reading and one Wet reading before the first live run. Those two readings calibrate the probe. Connect the probe through an ADS1115 on I2C or an MCP3008 on SPI. Power the probe and the converter from 3.3 V.

On the Pi, turn on I2C. Turn on SPI only if you use the MCP3008. Then:

```bash
sudo apt install -y python3-picamera2 python3-smbus python3-spidev i2c-tools
i2cdetect -y 1
```

`i2cdetect` should show `48` for an ADS1115 whose ADDR pin is tied to ground. The camera cable goes into the CSI socket. Check it with `rpicam-still -o test.jpg` before `./run.sh collect`.

## Train in Colab, run on the Pi

Upload this folder, including `data/leaf` and `data/moisture/readings.csv`, to Colab. Run `./run.sh train` and `./run.sh test`. Copy these three files back to the same paths on the Pi:

- `models/leaf_mobilenetv2.pt`
- `models/moisture_model.json`
- `data/moisture/calibration.json`

Then run `./run.sh live`.
