# Generative AI use

## 16 December 2026

- **Tool:** GitHub Copilot CLI.
- **Prompt/export:** Compare `PROJECT_PLAN.md` with the repository and produce and implement an ordered software plan.
- **Files affected:** `PROJECT_PLAN.md`, `README.md`, `requirements.txt`, `plant_health/collect.py`, `plant_health/config.py`, `plant_health/data_layout.py`, `plant_health/decide.py`, `plant_health/live.py`, `plant_health/dashboard.py`, `plant_health/mqtt_link.py`, `plant_health/mqtt_security.py`, `plant_health/__main__.py`, and `tests/test_pipeline.py`.
- **How checked:** Ran both unit suites with `.venv/bin/python -m unittest tests/test_pipeline.py tests/test_corners.py`; all 21 tests passed in this environment.
- **Limitations:** No Raspberry Pi hardware, broker, certificates, sensor, camera, or network evidence was produced.
