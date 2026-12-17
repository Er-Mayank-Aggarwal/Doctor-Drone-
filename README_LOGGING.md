# Why Runs Are Stored in `logs/*.db` (SQLite)

Every simulation run writes a self-contained **SQLite database** (`logs/<run>.db`, managed by `EventLogger` in `core/logger.py`) so the full run is preserved on disk after the simulation ends.

---

## Why Store Data in SQLite `.db` Files?

1. **Generating report graphs (`plot_results.py`):**
   `plot_results.py` reads the newest `.db` file in `logs/` (or a specific path) to generate two PNG charts:
   * `<run>_health.png` — true battery % vs. the Doctor's health score per drone, with vertical lines marking when each fault was injected and when failure was confirmed.
   * `<run>_summary.png` — Doctor's error-control state timeline, active drone count over time, and a bar chart comparing first-warning vs. confirmed-detection latencies.

2. **Comparing algorithm experiments:**
   When you modify detection, scoring, or formation logic in `core/algorithms.py` or parameters in `config.py`, each `.db` file saves the exact `settings` alongside the resulting `metrics`, `telemetry`, and `swarm` data so you can compare runs in Python/pandas or DB Browser for SQLite without re-running.

3. **Full history beyond RAM:**
   While the 3D HUD only keeps `recent_events` in memory (`maxlen=500`), the SQLite database records **every** event, 1-second snapshot, and latency metric for the entire run (`main.py` calls `world.close()` on exit to flush and close cleanly).

4. **Headless timeline output (`run_headless.py`):**
   In single-run verbose mode, `run_headless.py` queries `SELECT * FROM events ORDER BY rowid` from the database to print the chronological event log in the terminal.

5. **Zero-setup portable storage:**
   Python's built-in `sqlite3` module stores all five tables in a single file per run—no external database server required.

---

## Tables Inside Each `logs/<run>.db`

| Table | Columns / What gets saved | When it is written |
|---|---|---|
| `events` | `(t, kind, drone, detail)` — injected faults, attacks, security rejections, status changes, mode changes, state transitions | Immediately as each event occurs |
| `telemetry` | `(t, drone, battery, motor, score, status, mode, x, y, z)` — ground truth alongside Doctor's score/status | Every `1.0` s (`TELEMETRY_LOG_INTERVAL`) |
| `swarm` | `(t, state, active)` — Doctor's state machine state and active drone count | On every state change and every `1.0` s |
| `metrics` | `(drone, fault, fault_t, first_warning_latency, detection_latency)` — ground-truth fault time vs. Doctor's warning/detection latency | On `world.close()` at the end of the run |
| `settings` | `(key, value)` — JSON-serialized snapshot of all uppercase constants from `config.py` | Once when the run starts |

*(When running tests or code with `SwarmWorld(config, log=False)`, database logging is skipped.)*
