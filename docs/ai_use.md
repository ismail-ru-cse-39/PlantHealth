# Generative AI use

## 16 December 2026

- **Tool:** GitHub Copilot CLI.
- **Prompt/export:** Compare `PROJECT_PLAN.md` with the repository and produce and implement an ordered software plan.
- **Files affected:** `PROJECT_PLAN.md`, `README.md`, `requirements.txt`, `plant_health/collect.py`, `plant_health/config.py`, `plant_health/data_layout.py`, `plant_health/decide.py`, `plant_health/live.py`, `plant_health/dashboard.py`, `plant_health/mqtt_link.py`, `plant_health/mqtt_security.py`, `plant_health/__main__.py`, and `tests/test_pipeline.py`.
- **How checked:** Ran both unit suites with `.venv/bin/python -m unittest tests/test_pipeline.py tests/test_corners.py`; all 21 tests passed in this environment.
- **Limitations:** No Raspberry Pi hardware, broker, certificates, sensor, camera, or network evidence was produced.

## 16 December 2026 — deployment documentation

- **Tool:** GitHub Copilot CLI.
- **Prompt/export:** Create a step-by-step deployment guide for both Raspberry Pis, including code placement.
- **Files affected:** `docs/deployment.md`, `README.md`, and `PROJECT_PLAN.md`.
- **How checked:** Compared the guide's stated current status, module placement, and available commands with the repository code and `PROJECT_PLAN.md`. Documentation-only change; no hardware deployment was performed.

## 16 December 2026 — two-Pi runtime

- **Tool:** GitHub Copilot CLI.
- **Prompt/export:** Implement a two-Raspberry-Pi system with sensor publishing on Pi A and inference, state handling, and dashboard on Pi B.
- **Files affected:** `plant_health/mqtt_client.py`, `plant_health/mqtt_nodes.py`, `plant_health/mqtt_link.py`, `plant_health/mqtt_security.py`, `plant_health/dashboard.py`, `plant_health/decide.py`, `plant_health/data_layout.py`, `plant_health/__main__.py`, `run.sh`, `requirements-sense.txt`, `deploy/mosquitto/`, `tests/test_pipeline.py`, `tests/test_corners.py`, `README.md`, `docs/deployment.md`, and `PROJECT_PLAN.md`.
- **How checked:** Ran both unit suites (25 tests), Python compile checks, CLI help, and checked that the sensor launcher reaches its missing-configuration error without installing/loading the inference stack. Verified normal startup does not rewrite the tracked readings CSV.
- **Limitations:** No physical Pi, live Mosquitto broker, certificate set, or network-interruption test was available. Hardware evidence is still required before marking plan items complete.

## 16 December 2026 — node role names

- **Tool:** GitHub Copilot CLI.
- **Prompt/export:** Replace confusing Pi A/Pi B runtime names with role-oriented names.
- **Files affected:** `plant_health/__main__.py`, `plant_health/mqtt_nodes.py`, `plant_health/mqtt_link.py`, `plant_health/mqtt_security.py`, `plant_health/mqtt_client.py`, `plant_health/collect.py`, `run.sh`, `requirements-sense.txt`, `deploy/mosquitto/acl.example`, `tests/test_pipeline.py`, `README.md`, `docs/deployment.md`, and `PROJECT_PLAN.md`.
- **How checked:** Searched for old runtime identifiers across the repository; ran both unit suites and CLI help for the renamed commands.

## 16 December 2026 — CA certificate deployment steps

- **Tool:** GitHub Copilot CLI.
- **Prompt/export:** Document a quick, self-managed local CA workflow for the private two-Pi deployment, with Pi B first and Pi A second.
- **Files affected:** `docs/deployment.md`.
- **How checked:** Reviewed command ordering, certificate paths, and file permissions against the Mosquitto example and runtime configuration; tested the OpenSSL signing and verification options with temporary certificates; `git diff --check` passed. Certificate commands still need to be run on the physical Pis.



## 16 December 2026 — runtime environment file templates

- **Tool:** GitHub Copilot CLI.
- **Prompt/export:** Help create the Pi A and Pi B environment files from deployment guide step 4.
- **Files affected:** `deploy/env/sense.env.example`, `deploy/env/decide.env.example`, and `docs/deployment.md`.
- **How checked:** Confirmed the templates use the runtime's expected variable names and certificate paths; `git diff --check` passed. Real environment files and passwords remain on the Pis.


- **Tool:** Cursor.
- **Prompt/export:** Explain the Pi B error in `error.txt` and write the retry command.
- **Files affected:** `solutionI.txt`.
- **How checked:** Compared the pasted OpenSSL output and the `scp` host-key prompt in `error.txt` with the certificate paths in `docs/deployment.md`.
- **Limitations:** The copy back to Pi A has not been confirmed on the Pis.

## 16 December 2026 — Pi A certificate install

- **Tool:** Cursor.
- **Prompt/export:** Write the Pi A sensor-start fix from the errorA.txt command into solutionA.txt.
- **Files affected:** `solutionA.txt`.
- **How checked:** Compared the install paths with `docs/deployment.md` and the sense-public.crt name used by the Pi B copy step.
- **Limitations:** The Pi A terminal traceback was not in errorA.txt. The install has not been confirmed on the Pi.

## 16 December 2026 — Pi A step 2

- **Tool:** Cursor.
- **Prompt/export:** Wrote step 2 into solutionA.txt from the deployment start order.
- **Files affected:** `solutionA.txt`.
- **Limitations:** The live sense/decide run is not yet confirmed on the Pis.

## 16 December 2026 — Pi A qudrat hosts step

- **Tool:** Cursor.
- **Prompt/export:** Cursor added step 3 to solutionA.txt.
- **Files affected:** `solutionA.txt`.
- **Limitations:** The live MQTT connection has not been confirmed.

## 16 December 2026 — final project report

- **Tool:** Cursor.
- **Files affected:** `docs/report/AI_At_The_Edge.pdf`.
- **Limitations:** This commit only adds the report files.

## 17 December 2026 — live probe moisture calibration

- **Tool:** Cursor.
- **Prompt/export:** User asked to replace table medians with live PCF8591 endpoints after telemetry showed 100% moisture.
- **Files affected:** `data/moisture/calibration.json`, `docs/ai_use.md`.
- **Limitations:** `dry_raw` 195.0 comes from the committed sense telemetry (probe in air). `wet_raw` 155.0 is interim until `./run.sh collect --moisture Wet` on the Pis; update both nodes with the measured water raw.

## 17 December 2026 — wet endpoint from live water sample

- **Tool:** Cursor.
- **Prompt/export:** User asked to set the wet calibration endpoint from the latest telemetry session.
- **Files affected:** `data/moisture/calibration.json`, `docs/ai_use.md`.
- **Limitations:** `wet_raw` 153.0 is the median of session 20261217 (41 rows, raw 152–154). `dry_raw` stays 195.0 from the earlier air rows.

## 17 December 2026 — Pi A broker name fix

- **Tool:** Cursor.
- **Prompt/export:** User asked to write the name-resolution fix into solutionA.txt from the new sense log.
- **Files affected:** `solutionA.txt`, `docs/ai_use.md`.
- **Limitations:** The log shows `[Errno -2] Name or service not known`. The hosts command is not yet confirmed on Pi A.

