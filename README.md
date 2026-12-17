# Doctor Drone – Secure Swarm Health Monitoring & Self-Healing Formation

A 3D Python simulator for a self-healing drone swarm. One **Doctor Drone (`DOCTOR`)** flies a mission loop and monitors **9 worker drones (`D1`–`D9`)** over **authenticated, encrypted telemetry** (ECDSA + ephemeral ECDH handshake → HKDF-SHA256 → AES-256-GCM). When faults or cyberattacks occur, the Doctor diagnoses each drone from telemetry alone, runs an **error-control state machine**, orders recovery actions, and reconfigures the swarm formation.

![3D simulator: D9 crashed after power loss, D6 lost its radio, the Doctor re-forms the swarm](screenshot.png)

> **Core design principle:** The Doctor **never** reads a worker drone's internal variables directly. It only sees what arrives in decrypted telemetry packets (plus silence when packets stop arriving).

---

## Quick Start

### Prerequisites
- Python 3.10+

### Installation

```bash
git clone https://github.com/Er-Mayank-Aggarwal/Doctor-Drone-.git
cd Doctor-Drone-

python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### Running the Simulator & Tools

| Task | Command | Notes |
|---|---|---|
| **3D Interactive Simulator** | `python main.py` | Launches the Ursina 3D scene + live HUD and writes SQLite logs to `logs/`. |
| **Headless Scripted Run** | `python run_headless.py` | Runs `HEADLESS_SCENARIO` (`120 s`) as fast as possible and prints the event timeline & summary JSON. |
| **Headless Random Faults** | `python run_headless.py --random 300 --runs 10` | Runs 10 seeded Monte Carlo experiments (`300 s` each) and prints average metrics. |
| **Generate Result Plots** | `python plot_results.py` | Reads the newest `logs/*.db` (or pass a `.db` path) and saves `<run>_health.png` and `<run>_summary.png`. |
| **Record Demo Video** | `python record_demo.py` | Renders the scripted demo to `demo.mp4` (requires optional `pip install imageio imageio-ffmpeg`). |
| **Run Automated Tests** | `pytest` | Runs all 33 unit and integration tests in `tests/`. |

### 3D Simulator Controls (`main.py`)

- **Select drone:** `1`–`9` or `Tab` / `Shift+Tab` (or click a drone/pill in the HUD)
- **Inject faults on selected drone:** `C` (comm loss), `B` (battery leak), `N` (motor warning), `M` (motor failure), `G` (GPS loss), `V` (sensor fault), `K` (power loss)
- **Simulate cyberattacks on selected drone:** `T` (tamper), `Y` (replay), `X` (spoof)
- **Simulation playback:** `Space` / `P` (pause/resume), `[` / `]` (slower/faster), `R` (toggle random faults), `I` (toggle infinite battery)
- **Camera:** `O` / `F` (cycle `Doctor` → `Selected` → `Free`), `H` (reset camera), Arrow keys (orbit), `+` / `-` (zoom), `Esc` (save log and quit)

---

## 1. System Architecture

The simulation engine in `core/` is completely decoupled from rendering (`viz/`) so the exact same world runs in the 3D viewer (`main.py`), headless experiments (`run_headless.py`), video export (`record_demo.py`), and automated tests (`tests/`).

```mermaid
flowchart LR
    subgraph Simulation["Simulation Core (core/)"]
        W["SwarmWorld (world.py)\nFixed 0.05s clock + metrics"]
        F["FaultInjector (faults.py)\n7 faults + 3 attacks"]
        D["Worker Drones D1..D9 (drone.py)\nPhysics, battery, modes"]
        N["Network (network.py)\nRadio link, 3% loss, attacker hooks"]
        S["Security (security.py)\nECDSA + ECDH -> AES-256-GCM"]
        DOC["DoctorDrone (doctor.py)\nState machine + formation"]
        ALG["Algorithms (algorithms.py)\nScore, classify, recover, formation"]
        LOG["EventLogger (logger.py)\nSQLite writer"]
    end

    subgraph Outputs["Visualization & Analysis (Read-Only)"]
        V3D["SwarmScene (viz/scene3d.py)\n3D drones, links, slots"]
        HUD["Dashboard (viz/hud.py)\nFleet table, security, logs"]
        PLT["plot_results.py\nHealth & summary PNGs"]
    end

    F -->|"Injects faults"| D
    F -->|"Tampers / injects packets"| N
    W -->|"Steps every 0.05s"| D
    W -->|"Steps every 0.05s"| DOC
    D -->|"Encrypted telemetry (0.5s)"| S
    S --> N
    N -->|"Delivers / drops / corrupts"| DOC
    DOC <-->|"Scores, classifies, plans"| ALG
    DOC -->|"Encrypted commands (0.5s)"| S
    W -->|"Events, snapshots, metrics"| LOG
    W -.->|"Reads state"| V3D
    W -.->|"Reads state"| HUD
    LOG -->|"logs/*.db"| PLT
```

---

## 2. How One Simulation Step Works (`SIM_DT = 0.05 s`)

Every `0.05` seconds (`20 Hz`), `SwarmWorld.step()` executes in this exact order:

1. **Random Faults:** If `RANDOM_FAULTS_ENABLED` is on, `FaultInjector.random_step()` rolls per-drone, per-second fault probabilities.
2. **Worker Drones (`D1`–`D9`):**
   - Drain incoming packets from `Network.receive_all(drone.name)` and decrypt commands (`FORMATION`, `RETURN_TO_BASE`, `LAND`).
   - Run `drone.update()` (battery drain, mode logic, kinematic movement toward formation slot or base pad).
   - Every `0.5 s` (`TELEMETRY_INTERVAL`), seal an AES-256-GCM telemetry report and send it via `Network.send()`.
3. **Doctor Drone (`DOCTOR`):**
   - Move along `MISSION_WAYPOINTS` at `DOCTOR_SPEED` (`1.2 m/s`) and `CRUISE_ALTITUDE` (`6.0 m`).
   - Read all packets in its inbox (`doctor.receive()`), rejecting unknown senders, tampered ciphertexts, and replayed counters.
   - Run `doctor.evaluate()`: score and classify every active drone, advance the error-control state machine, and every `0.5 s` (`COMMAND_INTERVAL`) send encrypted `FORMATION` updates to active drones.
4. **Logging:** Record state changes immediately and write `telemetry` + `swarm` snapshots to SQLite every `1.0 s`.

---

## 3. Drone Physical Modes (`DroneMode`)

`DroneMode` represents what a drone is **physically doing** in the world (ground truth in `core/drone.py`):

```mermaid
stateDiagram-v2
    [*] --> FLYING : Spawned in formation
    FLYING --> RETURNING : Ordered RETURN_TO_BASE\nor LOST_LINK_TIMEOUT (8.0s)
    FLYING --> LANDING : Ordered LAND (emergency)
    FLYING --> FALLING : power_loss fault or battery = 0%
    RETURNING --> LANDING : Arrived above home_pad
    RETURNING --> FALLING : power_loss fault or battery = 0%
    LANDING --> LANDED : Altitude y <= 0.05m
    LANDING --> FALLING : power_loss fault or battery = 0%
    FALLING --> CRASHED : Hit ground (y <= 0m)
```

| Mode | What the drone is doing |
|---|---|
| `FLYING` | Tracking its formation slot (`center + center_velocity * age + formation_offset`). If no command arrives for `1.5 s` (`3 * COMMAND_INTERVAL`), it **hovers** at `hold_position`. After `8.0 s` (`LOST_LINK_TIMEOUT`), it autonomously switches to `RETURNING`. |
| `RETURNING` | Flying toward its assigned `home_pad` above `BASE_POSITION = (-15, 0, -15)` at cruise altitude (`6.0 m`). Switches to `LANDING` when within `0.6 m` (`ARRIVAL_TOLERANCE`). |
| `LANDING` | Descending straight down slowly (speed capped at `min(max_speed, 1.5) m/s`). |
| `LANDED` | Stationary on the ground (`y = 0`); rotors stop spinning. |
| `FALLING` | All power lost (`powered = False`, `radio_ok = False`). Gravity (`9.81 m/s²`) accelerates it downward. |
| `CRASHED` | Impacted the ground while `FALLING`. |

---

## 4. Doctor's Diagnosis (`DroneStatus`) & Health Score

The Doctor evaluates each active drone using `core/algorithms.py` and colors its 3D model accordingly:

| Status | 3D Color | Meaning & Trigger Thresholds |
|---|---|---|
| `HEALTHY` | Green | Telemetry fresh (`<= 1.6 s`) and all sensors/battery/motor above warning levels. |
| `DEGRADED` | Yellow | Drone is still talking and kept in formation, but has a warning: `battery < 30%`, `motor < 0.70`, `gps_ok == False`, `sensor_ok == False`, or `processing_ok == False`. |
| `SUSPECT` | Orange | No valid telemetry received for `> 1.6 s` (`HEARTBEAT_TIMEOUT`). Prevents brief radio packet loss (`3%`) from triggering false exclusions. |
| `CRITICAL` | Red | Confirmed hardware/mission failure while still reporting: `motor < 0.35`, `battery < 15%`, or `mode` in `("RETURNING", "LANDING", "LANDED")`. |
| `LOST` | Red | No valid telemetry received for `> 4.0 s` (`CONFIRM_TIMEOUT`). |
| `EXCLUDED` | Grey | Removed from `doctor.active`; remaining drones close the gap in the formation. |

### Baseline Health Score (`0` to `100`)

`compute_health_score()` computes a weighted sum:

- **Battery:** `30%` (`battery / 100`)
- **Motor health:** `30%` (`motor`)
- **Freshness:** `15%` (`1 - seconds_since_report / 4.0`)
- **GPS OK:** `10%`
- **Sensor OK:** `10%`
- **Processing OK:** `5%`

If no report has ever arrived (`report is None`), the score is `0.0`.

---

## 5. Doctor's Error-Control State Machine (`SwarmState`)

```mermaid
stateDiagram-v2
    [*] --> NORMAL
    NORMAL --> WARNING : Active drone becomes DEGRADED or SUSPECT
    WARNING --> NORMAL : All active drones return to HEALTHY

    NORMAL --> ERROR_CONTROL : Drone becomes CRITICAL or LOST
    WARNING --> ERROR_CONTROL : Drone becomes CRITICAL or LOST

    ERROR_CONTROL --> RECOVERY_EVALUATION : Failed drone excluded\nand recovery order sent
    RECOVERY_EVALUATION --> RECONFIGURING : plan_formation() succeeds\n(active >= 2)
    RECOVERY_EVALUATION --> NO_SAFE_FORMATION : active < 2\n(all drones ordered home)

    RECONFIGURING --> NORMAL : Slots reached (or 30s timeout)\nand no warnings
    RECONFIGURING --> WARNING : Slots reached (or 30s timeout)\nand warning remains
```

---

## 6. Faults: What Happens on What

Every fault in `core/faults.py` modifies the target drone's **ground-truth state** and records a timestamp so `SwarmWorld` can measure **first-warning latency** and **confirmation latency**.

| Fault (Key) | Effect on Worker Drone | What Doctor Sees in Telemetry | Doctor Diagnosis & Order | What Happens Next in the Swarm |
|---|---|---|---|---|
| **Comm Loss** (`C`) | `radio_ok = False`. Drone keeps `FLYING` normally, cannot send or receive packets. | Complete silence (`seconds_since_report` climbs). | `> 1.6 s` → `SUSPECT` (Orange)<br>`> 4.0 s` → `LOST` (Red) → `EXCLUDED`<br>Order: **`NONE`** (radio dead) | Remaining drones re-form circle. Silent drone hovers after `1.5 s`, then flies home autonomously after `8.0 s` (`LOST_LINK_TIMEOUT`) and lands. |
| **Battery Leak** (`B`) | `drain_multiplier = 15.0`. Battery drains 15× faster (`~3.75%/s`). | Reports rapidly falling `battery` %. | `< 30%` → `DEGRADED` (Yellow)<br>`< 15%` → `CRITICAL` (Red) → `EXCLUDED`<br>Order: **`RETURN_TO_BASE`** | Drone flies to its `home_pad` and lands; remaining drones re-form. *(If far from base when hitting 15%, battery can hit `0%` mid-return → `FALLING` → `CRASHED`.)* |
| **Motor Warning** (`N`) | `motor_health` drops to `0.60`. Max speed drops to `60%`; battery drains `1.4×` faster. | Reports `motor = 0.60`. | `< 0.70` → `DEGRADED` (Yellow)<br>Swarm state → `WARNING`<br>Order: **None (kept in team)** | Drone remains in formation while monitored. |
| **Motor Failure** (`M`) | `motor_health` drops to `0.25`. Max speed drops to `30%`; battery drains `1.75×` faster. | Reports `motor = 0.25`. | `< 0.35` → `CRITICAL` (Red) → `EXCLUDED`<br>Order: **`LAND`** (emergency landing in place) | Drone immediately descends straight down (`LANDING` → `LANDED`) wherever it is; remaining drones close the circle. |
| **GPS Loss** (`G`) | `gps_ok = False`. Drone still flies via velocity/position controller, but loses coordinates. | Reports `gps_ok = False` and `position = None`. | `DEGRADED` (`"GPS lost"`, Yellow)<br>Swarm state → `WARNING`<br>Order: **None (kept in team)** | Drone stays in formation. During `RECONFIGURING`, `_formation_reached()` skips checking drones with `position is None` so it never blocks recovery. |
| **Sensor Fault** (`V`) | `sensor_ok = False`. | Reports `sensor_ok = False`. | `DEGRADED` (`"sensor fault"`, Yellow)<br>Health score drops by `10` pts<br>Swarm state → `WARNING` | Drone stays in formation under watch. |
| **Power Loss** (`K`) | `powered = False`, `radio_ok = False`. Mode jumps straight to `FALLING` → `CRASHED`. | Complete silence (radio died with power). | `> 1.6 s` → `SUSPECT` (Orange)<br>`> 4.0 s` → `LOST` (Red) → `EXCLUDED`<br>Order: **`NONE`** | Drone tumbles and crashes on the ground (`CRASHED`); remaining drones re-form a new circle. |

**Fleet-wide abort (`NO_SAFE_FORMATION`):** If cumulative failures leave fewer than `MIN_DRONES_FOR_FORMATION` (`2`) active drones, `plan_formation()` returns `None`. The Doctor enters `NO_SAFE_FORMATION` and sends `RETURN_TO_BASE` to every remaining active drone.

---

## 7. Security Architecture & Attacks: What Happens on What

### Cryptographic Handshake & Encrypted Channel (`core/security.py`)

Before flight, each drone gets an **ECDSA P-256** `Identity` whose public key is pre-registered in `doctor.registry` (and each drone knows `doctor.identity.public_key`).

```mermaid
sequenceDiagram
    participant D as Worker Drone (D1..D9)
    participant DOC as Doctor Drone (DOCTOR)

    Note over D,DOC: Pre-flight: Public ECDSA keys provisioned
    D->>DOC: HELLO: drone_id, eph_pub_D, ECDSA_Sign(drone_id + eph_pub_D)
    DOC->>DOC: Check registry + Verify ECDSA signature
    DOC->>D: REPLY: eph_pub_DOC, ECDSA_Sign(transcript)
    D->>D: Verify Doctor ECDSA signature
    Note over D,DOC: Both run ECDH + HKDF-SHA256 -> (uplink_key, downlink_key)

    loop Every 0.5s Telemetry / Commands
        D->>DOC: AES-256-GCM(nonce, AAD="D1->DOCTOR#cnt", telemetry)
        DOC->>DOC: 1. Verify AES-GCM tag (AUTH_FAIL if bad)\n2. Check cnt > rx_last_counter (REPLAY if old)
    end
```

### Cyberattacks (`core/faults.py` + `core/network.py`)

| Attack (Key) | What the Attacker Does | What Fails Inside `SecureLink.open()` | Outcome & Logged Counter |
|---|---|---|---|
| **Tamper** (`T`) | Adds the drone to `network.tamper_next`. On its next transmission, `Network.send()` flips one byte in the middle of `ciphertext` (`ct[len(ct)//2] ^= 0xFF`). | AES-256-GCM authentication tag verification throws `InvalidTag` → raises `SecurityError("AUTH_FAIL")`. | Packet is dropped before reaching `HealthRecord`; `doctor.security["AUTH_FAIL"]` and `rec.auth_failures` increment; logged as `SECURITY`. |
| **Replay** (`Y`) | Grabs the last packet saved on air (`network.captured[drone.name]`) and injects a copy directly into `DOCTOR`'s inbox via `network.inject()`. | AES-GCM succeeds (it was a real packet), **then** `packet["counter"] <= self.rx_last_counter` fails → raises `SecurityError("REPLAY")`. | Stale telemetry is rejected; `doctor.security["REPLAY"]` and `rec.replays_blocked` increment; logged as `SECURITY`. |
| **Spoof** (`X`) | Attacker creates a fake `SecureLink` with random 32-byte keys and `tx_counter = 10^6`, sealing a forged `"all healthy"` (`battery=100, motor=1.0`) report in the drone's name, and calls `network.inject()`. | AES-256-GCM tag verification fails immediately (`InvalidTag`) because the attacker lacks the real `uplink_key`. (Checked **before** the counter so `rx_last_counter` cannot be pushed forward to `10^6`!) | Forged packet is dropped (`AUTH_FAIL`); `doctor.security["AUTH_FAIL"]` increments; drone's true status is unaffected. |

*(Additionally, any packet from an unregistered name like `"D99"` triggers `UNKNOWN_SENDER` in `doctor.receive()`.)*

---

## 8. Scripted Scenario Timeline (`HEADLESS_SCENARIO` in `config.py`)

When running the built-in scripted demo (`HEADLESS_DURATION = 120 s`), events occur in this order:

| Time | Target | Event | Expected System Behavior |
|---|---|---|---|
| `10.0 s` | `D3` | `comm_loss` | `D3` goes silent → `SUSPECT` (`~11.6 s`) → `LOST` (`~14.0 s`) → excluded; 8 drones re-form circle; `D3` autonomously flies home at `~18 s`. |
| `20.0 s` | `D5` | `tamper` | Corrupted packet rejected (`AUTH_FAIL`); `D5` remains `HEALTHY`. |
| `22.0 s` | `D5` | `replay` | Re-sent packet blocked (`REPLAY`); `D5` remains `HEALTHY`. |
| `25.0 s` | `D7` | `spoof` | Forged healthy packet rejected (`AUTH_FAIL`). |
| `30.0 s` | `D2` | `battery_leak` | `D2` drains 15× faster → `DEGRADED` (`<30%`) → `CRITICAL` (`<15%`) → excluded & ordered `RETURN_TO_BASE`. |
| `45.0 s` | `D6` | `motor_failure` | `D6` motor drops to `0.25` → immediately `CRITICAL` → excluded & ordered emergency `LAND` in place. |
| `60.0 s` | `D4` | `gps_loss` | `D4` reports `position=None` → `DEGRADED` (`"GPS lost"`), kept in formation. |
| `75.0 s` | `D8` | `power_loss` | `D8` loses power & radio → `FALLING` → `CRASHED`; Doctor marks `SUSPECT` → `LOST` → excluded and re-forms remaining drones. |

---

## 9. Module & Output Reference

| File | Responsibility |
|---|---|
| [`config.py`](config.py) | All parameters: fleet size (`9`), waypoints, base pads, `SIM_DT = 0.05 s`, battery rates, `PACKET_LOSS_PROBABILITY = 0.03`, timeouts, thresholds, and `HEADLESS_SCENARIO`. |
| [`core/states.py`](core/states.py) | Enums: `DroneStatus`, `SwarmState`, `DroneMode`, `RecoveryAction`. |
| [`core/security.py`](core/security.py) | `Identity` (ECDSA P-256), `establish_session` (ECDH + HKDF-SHA256), `SecureLink` (AES-256-GCM + AAD + replay counter). |
| [`core/network.py`](core/network.py) | `Network`: link reachability, random packet loss, packet capture, mid-air tampering, attacker injection. |
| [`core/drone.py`](core/drone.py) | Worker `Drone`: kinematic movement, battery drain, command handling, autonomous lost-link return, telemetry creation. |
| [`core/doctor.py`](core/doctor.py) | `DoctorDrone`: mission flight, telemetry decryption, `HealthRecord` database, `_state_machine()`, and formation commands. |
| [`core/algorithms.py`](core/algorithms.py) | Pluggable algorithms: `compute_health_score`, `classify_drone`, `choose_recovery_action`, `plan_formation`. |
| [`core/faults.py`](core/faults.py) | `FaultInjector`: applies the 7 faults and 3 attacks (manual, scripted, or random). |
| [`core/world.py`](core/world.py) | `SwarmWorld`: ties all modules together, runs `step()`, tracks ground-truth latencies and false positives/alarms. |
| [`core/logger.py`](core/logger.py) | `EventLogger`: writes SQLite tables `events`, `telemetry`, `swarm`, `metrics`, and `settings` into `logs/*.db`. |
| [`viz/scene3d.py`](viz/scene3d.py) | Read-only Ursina 3D scene (`SwarmScene`): terrain, route, landing pads, quadcopters, live links, and formation slot markers. |
| [`viz/hud.py`](viz/hud.py) | Read-only 2D overlay (`Dashboard`): fleet status table, `D1`–`D9` pills, ground-truth vs. Doctor inspector, security counters, event log. |
| [`main.py`](main.py) | Interactive 3D simulator loop with fixed-timestep accumulator and keyboard/button fault controls. |
| [`run_headless.py`](run_headless.py) | Fast non-graphical experiment runner (`SwarmWorld.run`) with summary metrics. |
| [`record_demo.py`](record_demo.py) | Renders `HEADLESS_SCENARIO` directly to `demo.mp4`. |
| [`plot_results.py`](plot_results.py) | Generates `<run>_health.png` and `<run>_summary.png` from SQLite logs. |
| [`tests/test_core.py`](tests/test_core.py) & [`tests/test_report_cases.py`](tests/test_report_cases.py) | Pytest suites covering cryptography, fault detection rules, state machine transitions, formation geometry, and `NO_SAFE_FORMATION` (`TC01`–`TC21`). |

---

## 10. Additional Documentation & Project Artifacts

- **3D Rendering & UI Architecture:** [README_ANIMATION.md](README_ANIMATION.md)
- **Encrypted Packet Flow:** [README_PACKETS.md](README_PACKETS.md)
- **SQLite Logging Schema & Metrics:** [README_LOGGING.md](README_LOGGING.md)
- **Recorded Demo Video:** [demo.mp4](demo.mp4)
- **Presentation Slides:** [Doctor_Drone_Presentation.pptx](Doctor_Drone_Presentation.pptx)
- **Study Notes:** [Doctor_Drone_Study_Notes.pdf](Doctor_Drone_Study_Notes.pdf)
- **Project Report:** [Minor_Report_Final.pdf](Minor_Report_Final.pdf)
