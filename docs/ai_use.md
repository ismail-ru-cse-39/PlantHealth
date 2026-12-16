# Generative AI use

## 16 December 2026

- **Tool:** GitHub Copilot CLI.
- **Prompt/export:** Compare `PROJECT_PLAN.md` with the repository and produce and implement an ordered software plan.
- **Files affected:** `PROJECT_PLAN.md`, `README.md`, `requirements.txt`, `plant_health/collect.py`, `plant_health/config.py`, `plant_health/data_layout.py`, `plant_health/decide.py`, `plant_health/live.py`, `plant_health/dashboard.py`, `plant_health/mqtt_link.py`, `plant_health/mqtt_security.py`, `plant_health/__main__.py`, and `tests/test_pipeline.py`.
- **How checked:** Ran both unit suites with `.venv/bin/python -m unittest tests/test_pipeline.py tests/test_corners.py`; all 21 tests passed in this environment.
- **Limitations:** No Raspberry Pi hardware, broker, certificates, sensor, camera, or network evidence was produced.

## 16 December 2026, Ismail branch

- **Tool:** Cursor, generative model.
- **Prompt/export:** Review `PROJECT_PLAN.md` against the measured training run and the Pi faults already seen, then put the corrections on branch `ismail`.
- **Files affected:** `PROJECT_PLAN.md`, `docs/ai_use.md`.
- **How checked:** Leaf figures were taken from a fresh `plant_health test` on 16 December 2026: 420 photographs, accuracy 0.948, macro F1 0.948, cutoff 0.50. Moisture accuracy 0.926 on 2,313 rows. The label bands and calibration endpoints 18 and 73 were read from the training table and `data/moisture/calibration.json`. No checklist item was marked `[x]`.
- **Limitations:** No new Raspberry Pi run was made for this edit.

## 16 December 2026, two-Pi code

- **Tool:** Cursor, generative model.
- **Prompt/export:** Change the code so Pi A publishes probe readings and Pi B decides, matching `PROJECT_PLAN.md`.
- **Files affected:** `plant_health/sense.py`, `plant_health/live.py`, `plant_health/mqtt_link.py`, `plant_health/mqtt_security.py`, `plant_health/dashboard.py`, `plant_health/sensors.py`, `plant_health/moisture_model.py`, `plant_health/data_layout.py`, `plant_health/__main__.py`, `tests/test_pipeline.py`, `README.md`, `PROJECT_PLAN.md`, `docs/ai_use.md`.
- **How checked:** Unit tests for the topic rights, the two published topics, a buffered message staying stale, and a failed camera keeping a fresh leaf. The leaf checkpoint and its 0.948 score were not retrained.
- **Limitations:** No broker, certificates, Sense HAT, camera, or second Pi was used. Checklist items stay `[~]` or `[ ]`.

## 16 December 2026, deployment guide

- **Tool:** Cursor, generative model.
- **Prompt/export:** Write a short step-by-step deployment guide that matches the `ismail` code.
- **Files affected:** `DEPLOYMENT.md`, `README.md`, `docs/ai_use.md`.
- **How checked:** Commands, environment names, ports, topics, and the calibration path were read from `run.sh`, `mqtt_link.py`, `mqtt_security.py`, `sense.py`, and `live.py`.
- **Limitations:** The certificate commands were not run on a Pi. Mosquitto was not started.
