# Plant Health Monitoring: Project Plan

AI at the Edge, Edge AI System project (30%), team of two.
Last updated: 16 December 2026.

## 0. Rules for the agent

1. Check this file first whenever there is doubt.
2. If sources conflict, the order is: official brief, then this file, then code, then README.
3. Keep the official brief in the repo as `docs/brief.md`. If it and this file do not answer a question, ask the team. Do not guess.
4. Never invent results, references, measurements or session records.
5. Mark an item `[x]` only when it works on the Pi hardware **and** the evidence file exists. Write the evidence path beside it.
6. After each task, update the checklist, the progress table (section 8) and the change log (section 11).
7. Log every use of generative AI in `docs/ai_use.md`: tool, prompt or export, files affected, and how the output was checked.
8. Never commit passwords, private keys, certificates' `.key` files or personal data.

**Status marks:** `[ ]` not started, `[~]` started or in the README but not proven on the Pis, `[x]` done with evidence.

## 1. Project summary

A local-first system that reads soil moisture and a leaf photograph, classifies plant condition on a Raspberry Pi, and shows the result on an LED matrix and a dashboard. It runs without internet access.

- Leaf classes, fixed order: Damaged, Healthy, Wilting, Yellowing
- Moisture classes: Dry, Adequate, Wet
- Safe tabletop demo only

### Confirmed facts

| Item | Status |
| --- | --- |
| Two Raspberry Pis with Sense HATs | Available, from the team. Board model and OS version are still open. |
| Camera and soil probe (via PCF8591) | Not confirmed. One PCF8591 read returned, then the Sense HAT constructor crashed because that board was absent. No live plant decision was saved. `/dev/i2c-1` exists only after I2C is enabled and the Pi is rebooted. |
| Leaf data | 2,800 supplied JPEGs, 700 per class, marker `v2-wilt-levels-2to4`. Licence and public name are still open. Photographs from our Pi camera are not in the scored test split. |
| Session records | Being kept |

## 2. Design (proposed, change only by team decision)

| Node | Hardware | Job |
| --- | --- | --- |
| Pi A (sensing) | Sense HAT, PCF8591, soil probe | Read, timestamp, store, buffer and publish readings. Show offline status. |
| Pi B (decision) | Sense HAT, camera | MQTT broker, leaf inference, state engine, storage, Flask dashboard, joystick override |

```mermaid
flowchart LR
  P[Soil probe] --> ADC[PCF8591] -->|I2C| A[Pi A]
  SA[Sense HAT A] --> A
  A -->|MQTT over mutual TLS| B[Mosquitto on Pi B]
  B --> S[State engine on Pi B]
  C[Camera] -->|CSI| M[Leaf model] --> S
  S --> L[LED matrix]
  S --> D[Flask dashboard]
  J[Joystick] --> S
```

Photographs stay on Pi B and never cross the network.

**Wiring notes**
- PCF8591: address `0x48`, I2C bus 1, probe on AIN0, powered from 3.3 V.
- The Sense HAT covers the GPIO header, so Pi A likely needs a stacking header.
- The Pi's heat can raise Sense HAT temperature readings. Measure and report this.

### State rules (checked in this order)

1. Manual override active: show the chosen state.
2. A required reading is missing or stale: `UNKNOWN`.
3. Moisture is Dry or Wet: `NEEDS_ATTENTION`.
4. Leaf probability is below the cutoff: `UNKNOWN`.
5. Leaf is not Healthy: `NEEDS_ATTENTION`.
6. Otherwise: `HEALTHY`.

This changes the current README rule, where an uncertain Healthy leaf gives "Not healthy".

| Setting | Proposed value |
| --- | --- |
| Moisture sampling | every 5 s |
| Moisture stale after | 15 s |
| Leaf inference | every 10 min and on moisture class change (configurable, shorter for the demo) |
| Leaf result stale after | 11 min |
| Hysteresis | 3 matching readings before a change |
| Override | highest priority, 30 s, then automatic |
| LED colours | green HEALTHY, red NEEDS_ATTENTION, blue UNKNOWN |

### MQTT topics

| Topic | Publisher | QoS |
| --- | --- | --- |
| `plant/pi-a/telemetry/raw` | Pi A | 0 |
| `plant/pi-a/telemetry/features` | Pi A | 1 |
| `plant/pi-a/status` | Pi A | 1 |
| `plant/pi-b/status` | Pi B | 1 |
| `plant/pi-b/command` | Pi B | 1 |

ACLs: `pi-a` may publish to `plant/pi-a/#` and subscribe to `plant/pi-b/command`. `pi-b` may subscribe to `plant/pi-a/#` and publish to `plant/pi-b/#`.

### Offline behaviour

- Broker unreachable: Pi A shows offline, keeps the local moisture reading on its LED, and buffers up to 100 messages (about 8 minutes at 5 s, oldest dropped first).
- Pi B keeps running leaf inference and the dashboard. Moisture goes stale, so the state becomes `UNKNOWN`.
- Replayed messages keep their original timestamp and are flagged `buffered`, so they are never treated as fresh.
- Pi B serves local time to Pi A, so timestamps agree without internet.
- All packages and model weights are installed beforehand. Live mode must not download anything.

## 3. Research questions and success criteria

- **RQ1:** Does int8 quantisation reduce leaf inference latency on the Pi while losing no more than 5 percentage points of accuracy?
- **RQ2:** Does QoS 1 lose fewer messages than QoS 0 during a broker outage?

Proposed targets (confirm after the first measurements, and record any change and why):

| Measure | Target |
| --- | --- |
| Leaf accuracy, public test set | at least 85% |
| Leaf accuracy, our own photos | report separately |
| Median leaf inference latency | under 1 s |
| LED update after a confirmed state change | under 500 ms |
| QoS 1 message loss | under 1% |
| Override success | 100% of test attempts |

## 4. Requirements checklist

All ten are mandatory, and both students must contribute to every one. Evidence goes in `evidence/R<n>/`.

### R1 Purpose and architecture
- [~] Use case defined
- [~] Two research questions agreed
- [~] Measurable success criteria agreed
- [~] Diagram: both Pis, sensors, broker, storage, inference, interfaces, trust boundaries
- [ ] Justification for local rather than cloud processing

### R2 Data collection
- [~] UTC timestamps, stored in CSV or SQLite
- [~] Units, device ID, session ID and quality flags on every reading
- [ ] Sampling rate and sensor placement justified
- [ ] Sensor specifications compared with repeated measurements (suggest 50)
- [ ] Each image labelled with its source: public or own

### R3 Processing and data quality
- [~] At least two processing techniques (calibration, normalisation, augmentation exist)
- [ ] Before and after effect documented for each
- [~] Missing values flagged (currently blank temperature and humidity become 0, fix this)
- [~] Out-of-range readings and unit consistency handled
- [~] Learned parameters fitted on training data only

### R4 MQTT middleware
- [~] Publish and subscribe with separate telemetry, status and command topics
- [~] QoS settings
- [~] In-memory buffer, maximum 100 messages
- [~] Reconnect with exponential back-off (suggest 1 s to 60 s with jitter)
- [~] Visible offline indicator (Pi A shows O on the LED and publishes `online: false`; not yet photographed on the hardware)
- [ ] MQTT justified against HTTP or CoAP

### R5 Context awareness
- [~] At least two sensor inputs, two states and an unknown state
- [~] Freshness thresholds
- [~] Hysteresis
- [~] Manual override with explicit priority and duration
- [~] Every state change logged with reason and timestamp

### R6 Edge AI and optimisation
- [ ] Non-ML baseline for leaves (suggest colour ratios) and 30/70 moisture thresholds
- [~] Trained model: MobileNetV2 with a frozen ImageNet trunk and a new four-class head. On the supplied split, 420 held-out photographs scored accuracy 0.948 and macro F1 0.948. The validation cutoff is 0.50. This run was on a computer. Inference on the Pi with no internet is still open.
- [ ] Optimised variant: int8 (dynamic quantisation alone does little for a convolutional network, so use static quantisation or TFLite)
- [ ] All variants compared on the same test split
- [ ] Inference proven on the Pi with no internet
- [ ] Out-of-distribution input (not a leaf, dark, blurred) and model failure handled
- [ ] Failed optimisation attempts reported

**Moisture model caution:** the moisture model scored accuracy 0.926 on 2,313 held-out rows. Dry, Adequate, and Wet were mapped from the public table's dryness grade, and those grades sit in separate soil-moisture bands: High 10–26, Medium 27–54, Low 55–90. Logistic regression mostly relearns those bands. Keep this model only if a later set is labelled independently of the moisture number, and say so in the article. The leaf model is the main AI. The stored calibration endpoints, dry raw 18 and wet raw 73, are medians from that table. A live percent needs a dry-in-air reading and a wet-in-water reading from the PCF8591.

### R7 Interface
- [~] Flask dashboard: readings with units, data age, prediction, state, device status
- [~] LED matrix feedback (code sets green, red, and blue; not yet seen on a Sense HAT)
- [~] Joystick control with keyboard equivalents on the dashboard (up, down, and middle; the dashboard posts to the same state engine when `decide` starts it)
- [ ] State recognition accuracy tested and reported
- [ ] Override success rate tested and reported

### R8 Cybersecurity
- [~] Unique credentials per device
- [~] Mutual TLS with certificate verification
- [ ] Anonymous access disabled
- [~] Least-privilege topic ACLs (template in `mqtt_security.py`; the Pi broker has not loaded it)
- [ ] Secrets in environment variables or an untracked config file
- [ ] Rejection tested: unauthorised client
- [ ] Rejection tested: invalid certificate
- [~] Rejection tested: malformed command

### R9 Benchmarking
Rules: at least 3 independent runs of 200 messages per condition. One sender-side `time.monotonic()` clock, same method in every run. For message latency, Pi B echoes each message and Pi A times the round trip, so QoS 0 and 1 are measured alike. For inference, time on Pi B with the same clock method for every model. Keep all raw logs and scripts.

- [ ] QoS 0 against QoS 1
- [ ] Raw against derived-feature telemetry
- [ ] Baseline against trained against optimised inference latency
- [ ] Median and 95th percentile latency
- [ ] Throughput (msg/s)
- [ ] Missing and duplicate counts (use sequence numbers)

### R10 LESI analysis (500 to 700 words, inside Discussion)
- [ ] Stakeholders, privacy, data protection
- [ ] Fairness, explainability, autonomy
- [ ] Environmental sustainability
- [ ] Every risk linked to a safeguard

## 5. Data rules

- Record for each public dataset: name, link, licence and image count per class. Confirm the licence allows copies in our repository.
- Our own photos: no people, faces or location metadata.
- Photos of the same plant or leaf stay in the same split.
- Keep existing test images in the test split. Never train or tune on them.
- Report public and own-photo results separately, to show how well the model transfers to our camera.

## 6. Deliverables

### Journal article: 2,700 to 3,300 words (target 3,000)
Counts abstract, prose, tables and captions. Excludes title, names, references, declarations and appendices.

- [ ] Title, abstract, keywords: problem, method, actual findings, main limitation
- [ ] Introduction and related work: research questions, 6 to 8 external sources, at least 3 peer-reviewed
- [ ] Materials and methods: architecture, hardware and software, data and splits, pipeline, model, middleware, security, evaluation
- [ ] Iterative implementation: milestones, alternatives, changes, linked to session records
- [ ] Results: sensor, communication, AI, security, recovery, usability, with units and variation
- [ ] Discussion: answers to RQs, comparison with literature, limitations, LESI
- [ ] Conclusion, future work, Harvard references, data and code availability, contributions, AI use declaration
- [ ] Appendices: traceability table, session records, security evidence

### Session records (every session, supervised or not, 150 to 250 words)
ID, date, time, participants; objective and requirement; methods and alternatives; each person's contribution; challenges and fixes; actual outcome and each person's learning; next task and owner. Each student writes their own contribution and learning. Record failed attempts.

- [~] Records kept for every session so far (agent: check they have all fields)

### Traceability table

| Requirement | Implementation or file | Test and result | Session and contributor |
| --- | --- | --- | --- |
| R1 to R10 | to fill | to fill | to fill |

### Submission (Blackboard, by 23:59 on the deadline)
- [ ] PDF: `AITE_Project_StudentID1_StudentID2.pdf`, with no credentials, keys or identifiable personal data
- [ ] Archive (`.zip` or `.tar.gz`, same name): code, models, safe sample data or generator, training and benchmark scripts, sanitised config, raw results, session records
- [ ] GitHub repository with matching name, shared with `StartkaCZ`
- [ ] Final commit ID in README
- [ ] README: Pi model, OS, Python and dependency versions
- [ ] README: install, configure, start, stop and test commands that reproduce the system
- [ ] README: known limitations
- [ ] Borrowed code cited with licences
- [ ] Video, 2 minutes maximum, with captions or transcript: live sensing, two-Pi messaging, on-Pi inference, LED and dashboard, override, working through a network interruption
- [ ] Live demonstration rehearsed

## 7. Order of work

1. Confirm open items (section 9).
2. Set up both Pis, save hardware evidence, record versions.
3. R2 and R3: data format, quality flags, missing values.
4. R4: MQTT between the two Pis, buffering and reconnect.
5. R8: TLS, credentials and ACLs, before building more on MQTT.
6. R5 and R7: state engine, LED, joystick, dashboard.
7. R6: baseline, evaluation, int8 model.
8. R9: benchmarks, once the system is stable.
9. R10, article, video, submission.

Start the article's methods section and the traceability table early and fill them as you go.

## 8. Progress

Count only `[x]` as complete. Item counts show remaining work, not marks.

| Area | Done | Started | Total |
| --- | --- | --- | --- |
| R1 | 0 | 4 | 5 |
| R2 | 0 | 2 | 5 |
| R3 | 0 | 4 | 5 |
| R4 | 0 | 5 | 6 |
| R5 | 0 | 4 | 5 |
| R6 | 0 | 1 | 7 |
| R7 | 0 | 3 | 5 |
| R8 | 0 | 4 | 8 |
| R9 | 0 | 0 | 6 |
| R10 | 0 | 0 | 4 |
| Deliverables | 0 | 1 | 19 |
| **All** | **0** | **28** | **75** |

**Verified completion: 0%**

## 9. Open items

| # | Question | Answer |
| --- | --- | --- |
| 1 | Submission deadline (check Blackboard) | |
| 2 | Names, student IDs, who is Student A and B | Md Ismail Hossain (C00328703) and A.S.S.M.Q-E-Elahy (C00329379). Which ID is Student A and which is Student B is still open. |
| 3 | Brief says UK GDPR. Is EU GDPR acceptable, as we are in Ireland? (ask lecturer) | |
| 4 | Public dataset name, link and licence | Moisture table: Dilshan, S., *Smart irrigation training data*, Kaggle, Apache 2.0, https://www.kaggle.com/datasets/suneradilshan/smart-irrigation-training-data. Leaf set: 2,800 JPEGs, marker `v2-wilt-levels-2to4`. The leaf set's public name and licence are still open. |
| 5 | Raspberry Pi models and OS version | One setup Pi ran Python 3.13. Board model and OS version are still open. |
| 6 | Current test accuracy of the leaf model | Accuracy 0.948 and macro F1 0.948 on 420 photographs from the supplied split. Cutoff 0.50, chosen on validation. This is not a score for Pi-camera photographs. |

## 10. Known limitations so far

- The Healthy decision is a rule over two outputs, not a jointly trained model.
- A new camera, light or background can change leaf predictions.
- Automated tests used injected readings and images, not the physical sensors.
- The leaf score of 0.948 is the supplied 2,800-image split. Our own camera photographs have no separate score yet.
- The moisture score of 0.926 relearns bands in the public table. It is not evidence that the probe model learned plant condition.
- Calibration endpoints 18 and 73 are table medians. They are not a PCF8591 air-and-water calibration.
- A live Healthy or Not healthy line from a plant on the bench has not been saved.

## 11. Change log

| Date | Change |
| --- | --- |
| 16 Dec 2026 | First version, from the brief, the current README and team answers. Drafted with generative AI (Claude): add to `docs/ai_use.md`. Code not yet inspected. |
| 16 Dec 2026 | Added state engine, CSV quality metadata, MQTT buffering/backoff and security validation, plus a Flask status/override dashboard. Added 21-test unit coverage. No hardware evidence collected. |
| 16 Dec 2026 | Ismail branch. Filled the measured leaf score, the names and IDs, and the moisture-table source. Corrected the hardware row: the camera and probe are not confirmed. Recorded that the moisture score relearns the public bands and that endpoints 18 and 73 are table medians. No checklist item moved to `[x]`. Drafted with generative AI (Cursor): see `docs/ai_use.md`. |
| 16 Dec 2026 | Code now matches the two-Pi flow. `sense` on Pi A publishes raw and features. `decide` on Pi B reads the camera and is the only state engine. A camera error keeps a leaf result for 11 minutes. Missing weather is no longer written as 0. Replayed MQTT messages are not fresh. No item marked `[x]`: this has not been run on the two Pis. |
