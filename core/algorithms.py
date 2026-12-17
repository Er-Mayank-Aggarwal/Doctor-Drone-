"""
=============================================================================
 algorithms.py   <<<  THIS IS YOUR FILE - WRITE YOUR ALGORITHMS HERE  >>>
=============================================================================

The Doctor Drone calls these four functions. Each one has a simple BASELINE
implementation so the simulation works from day one. Replace the bodies with
your own algorithms, keep the same inputs/outputs, and run the simulator
(3D: `python main.py`, experiments: `python run_headless.py`) to compare.

    compute_health_score()   -> how healthy is a drone? (0..100)
    classify_drone()         -> HEALTHY / DEGRADED / SUSPECT / CRITICAL / LOST
    choose_recovery_action() -> what to order a failed drone to do
    plan_formation()         -> new formation slots for the remaining drones

The Doctor only knows what arrived in telemetry (`report`). It cannot read
the drone's true state - that is exactly the detection problem.

`report` is either None (nothing received yet) or a dict like:
    {"t": 12.5, "battery": 78.3, "motor": 1.0, "gps_ok": True,
     "sensor_ok": True, "processing_ok": True,
     "position": [x, y, z] or None (GPS lost), "mode": "FLYING"}

Ideas to make it a research contribution:
  * health score: learn weights from data, use trends (battery slope) not
    just current values, predict "time until failure"
  * detection: adaptive heartbeat timeout (based on measured packet loss),
    Phi-accrual failure detector, majority vote from neighbour drones
  * formation: minimise total travel distance when re-assigning slots
    (Hungarian algorithm - scipy.optimize.linear_sum_assignment),
    V-shape / grid formations, collision-free paths
=============================================================================
"""
import math

from .states import DroneStatus, RecoveryAction


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


# ---------------------------------------------------------------------------
# 1) HEALTH SCORE
# ---------------------------------------------------------------------------
def compute_health_score(report, seconds_since_report, cfg) -> float:
    """Return a number 0 (dead) .. 100 (perfect).

    BASELINE: fixed weighted sum of the health signals.
    """
    if report is None:
        return 0.0

    battery = _clamp(report["battery"] / 100.0)
    motor = _clamp(report["motor"])
    gps = 1.0 if report["gps_ok"] else 0.0
    sensor = 1.0 if report["sensor_ok"] else 0.0
    processing = 1.0 if report["processing_ok"] else 0.0
    freshness = _clamp(1.0 - seconds_since_report / cfg.CONFIRM_TIMEOUT)

    score = (0.30 * battery + 0.30 * motor + 0.10 * gps + 0.10 * sensor
             + 0.05 * processing + 0.15 * freshness)
    return round(100.0 * score, 1)


# ---------------------------------------------------------------------------
# 2) FAULT DETECTION / CLASSIFICATION
# ---------------------------------------------------------------------------
def classify_drone(report, seconds_since_report, health_score, cfg):
    """Return (DroneStatus, reason_string).

    BASELINE: rule-based detection + fixed heartbeat timeouts.
    Note the two-step heartbeat check: SUSPECT first, LOST only after a longer
    timeout - this avoids false alarms from a few randomly lost packets.
    """
    # --- heartbeat monitoring ---
    if report is None:                                   # nothing received yet
        if seconds_since_report > cfg.CONFIRM_TIMEOUT:
            return DroneStatus.LOST, "never reported"
        if seconds_since_report > cfg.HEARTBEAT_TIMEOUT:
            return DroneStatus.SUSPECT, "no first report yet"
        return DroneStatus.HEALTHY, "waiting for first report"
    if seconds_since_report > cfg.CONFIRM_TIMEOUT:
        return DroneStatus.LOST, f"no heartbeat for {seconds_since_report:.1f}s"
    if seconds_since_report > cfg.HEARTBEAT_TIMEOUT:
        return DroneStatus.SUSPECT, f"missed heartbeats ({seconds_since_report:.1f}s)"

    # --- confirmed hardware failures ---
    if report["motor"] < cfg.MOTOR_CRITICAL:
        return DroneStatus.CRITICAL, f"motor failure ({report['motor']:.2f})"
    if report["battery"] < cfg.BATTERY_CRITICAL:
        return DroneStatus.CRITICAL, f"critical battery ({report['battery']:.0f}%)"
    if report["mode"] in ("RETURNING", "LANDING", "LANDED"):
        return DroneStatus.CRITICAL, f"drone left formation ({report['mode']})"

    # --- warnings ---
    problems = []
    if report["battery"] < cfg.BATTERY_WARNING:
        problems.append(f"low battery {report['battery']:.0f}%")
    if report["motor"] < cfg.MOTOR_WARNING:
        problems.append(f"weak motor {report['motor']:.2f}")
    if not report["gps_ok"]:
        problems.append("GPS lost")
    if not report["sensor_ok"]:
        problems.append("sensor fault")
    if not report["processing_ok"]:
        problems.append("processing fault")
    if problems:
        return DroneStatus.DEGRADED, ", ".join(problems)

    return DroneStatus.HEALTHY, "ok"


# ---------------------------------------------------------------------------
# 3) RECOVERY ACTION FOR A FAILED DRONE
# ---------------------------------------------------------------------------
def choose_recovery_action(status, reason, report, cfg) -> RecoveryAction:
    """BASELINE: motor problem -> land now; battery -> go home; lost -> nothing to send."""
    if status == DroneStatus.LOST:
        return RecoveryAction.NONE
    if "motor" in reason:
        return RecoveryAction.LAND
    return RecoveryAction.RETURN_TO_BASE


# ---------------------------------------------------------------------------
# 4) FORMATION RECONFIGURATION
# ---------------------------------------------------------------------------
def plan_formation(active_drone_ids, cfg, current_offsets=None):
    """Return {drone_id: (dx, dy, dz)} = slot of each drone RELATIVE to the Doctor,
    or None if no safe formation exists (the Doctor then aborts the mission).

    `current_offsets` = the slots before this failure (useful if you want to
    move drones as little as possible).

    BASELINE: evenly spaced circle, drones kept in id order.
    """
    n = len(active_drone_ids)
    if n < cfg.MIN_DRONES_FOR_FORMATION:
        return None

    offsets = {}
    for i, drone_id in enumerate(sorted(active_drone_ids)):
        angle = 2 * math.pi * i / n
        offsets[drone_id] = (cfg.FORMATION_RADIUS * math.cos(angle),
                             0.0,
                             cfg.FORMATION_RADIUS * math.sin(angle))
    return offsets
