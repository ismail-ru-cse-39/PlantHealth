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
| Two Raspberry Pis with Sense HATs | Available |
| Camera and soil probe (via PCF8591) | Working on real hardware (team statement, evidence still to be saved) |
| Leaf data | Mainly public data, plus some of our own photos |
| Session records | Being kept |

## 2. Design (proposed, change only by team decision)

| Node | Hardware | Job |
| --- | --- | --- |
| Sense node (physical Pi A) | Sense HAT, PCF8591, soil probe | Read, timestamp, store, buffer and publish readings. Show offline status. |
| Decide node (physical Pi B) | Sense HAT, camera | MQTT broker, leaf inference, state engine, storage, Flask dashboard, joystick override |

```mermaid
flowchart LR
  P[Soil probe] --> ADC[PCF8591] -->|I2C| A[Sense node (Pi A)]
  SA[Sense HAT A] --> A
  A -->|MQTT over mutual TLS| B[Mosquitto on decide node (Pi B)]
  B --> S[State engine on decide node]
  C[Camera] -->|CSI| M[Leaf model] --> S
  S --> L[LED matrix]
  S --> D[Flask dashboard]
  J[Joystick] --> S
```

Photographs stay on the decide node (physical Pi B) and never cross the network.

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
| `plant/sense/telemetry/raw` | Sense node | 0 |
| `plant/sense/telemetry/features` | Sense node | 1 |
| `plant/sense/status` | Sense node | 1 |
| `plant/decide/status` | Decide node | 1 |
| `plant/decide/command` | Decide node | 1 |

ACLs: `sense` may publish to `plant/sense/#` and subscribe to `plant/decide/command`. `decide` may subscribe to `plant/sense/#` and publish to `plant/decide/#`.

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
- [~] Visible offline indicator
- [ ] MQTT justified against HTTP or CoAP

### R5 Context awareness
- [~] At least two sensor inputs, two states and an unknown state
- [~] Freshness thresholds
- [~] Hysteresis
- [~] Manual override with explicit priority and duration
- [~] Every state change logged with reason and timestamp

### R6 Edge AI and optimisation
- [ ] Non-ML baseline for leaves (suggest colour ratios) and 30/70 moisture thresholds
- [~] Trained model: MobileNetV2 with frozen trunk
- [ ] Optimised variant: int8 (dynamic quantisation alone does little for a convolutional network, so use static quantisation or TFLite)
- [ ] All variants compared on the same test split
- [ ] Inference proven on the Pi with no internet
- [ ] Out-of-distribution input (not a leaf, dark, blurred) and model failure handled
- [ ] Failed optimisation attempts reported

**Moisture model caution:** if Dry/Adequate/Wet labels are derived from the moisture reading, logistic regression only relearns thresholds. Keep it only if labels are judged independently, and say so in the article. The leaf model is the main AI.

### R7 Interface
- [~] Flask dashboard: readings with units, data age, prediction, state, device status
- [~] LED matrix feedback
- [ ] Joystick control with keyboard equivalents on the dashboard
- [ ] State recognition accuracy tested and reported
- [ ] Override success rate tested and reported

### R8 Cybersecurity
- [~] Unique credentials per device
- [~] Mutual TLS with certificate verification
- [~] Anonymous access disabled
- [~] Least-privilege topic ACLs
- [~] Secrets in environment variables or an untracked config file
- [ ] Rejection tested: unauthorised client
- [ ] Rejection tested: invalid certificate
- [~] Rejection tested: malformed command

### R9 Benchmarking
Rules: at least 3 independent runs of 200 messages per condition. One sender-side `time.monotonic()` clock, same method in every run. For message latency, the decide node echoes each message and the sense node times the round trip, so QoS 0 and 1 are measured alike. For inference, time on the decide node with the same clock method for every model. Keep all raw logs and scripts.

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
| R7 | 0 | 2 | 5 |
| R8 | 0 | 6 | 8 |
| R9 | 0 | 0 | 6 |
| R10 | 0 | 0 | 4 |
| Deliverables | 0 | 1 | 19 |
| **All** | **0** | **29** | **75** |

**Verified completion: 0%**

## 9. Open items

| # | Question | Answer |
| --- | --- | --- |
| 1 | Submission deadline (check Blackboard) | |
| 2 | Names, student IDs, who is Student A and B | |
| 3 | Brief says UK GDPR. Is EU GDPR acceptable, as we are in Ireland? (ask lecturer) | |
| 4 | Public dataset name, link and licence | |
| 5 | Raspberry Pi models and OS version | |
| 6 | Current test accuracy of the leaf model | |

## 10. Known limitations so far

- The Healthy decision is a rule over two outputs, not a jointly trained model.
- A new camera, light or background can change leaf predictions.
- Automated tests used injected readings and images, not the physical sensors.

## 11. Change log

| Date | Change |
| --- | --- |
| 16 Dec 2026 | First version, from the brief, the current README and team answers. Drafted with generative AI (Claude): add to `docs/ai_use.md`. Code not yet inspected. |
| 16 Dec 2026 | Added state engine, CSV quality metadata, MQTT buffering/backoff and security validation, plus a Flask status/override dashboard. Added 21-test unit coverage. No hardware evidence collected. |
| 16 Dec 2026 | Added `docs/deployment.md` with Pi A/Pi B code placement, verified current commands, and explicit two-Pi integration blockers. Linked it from README. No hardware deployment performed. |
| 16 Dec 2026 | Added `sense` sensor-publisher and `decide` inference/dashboard MQTT runtimes, TLS-enforced client setup, Mosquitto TLS/ACL examples, role-specific launcher dependencies, and telemetry validation. Unit suite: 25 passing; no physical Pi or broker validation. |
| 16 Dec 2026 | Standardized user-facing node names as `sense` and `decide` in commands, MQTT topics, ACL identities, tests, and deployment documentation. Pi A/Pi B remain physical hardware labels only. |
