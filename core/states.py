"""
states.py - the named states used everywhere in the project.

Using Enums (instead of raw strings) means a typo becomes an error
instead of a silent bug.
"""
from enum import Enum


class DroneStatus(str, Enum):
    """What the DOCTOR believes about a drone (its diagnosis)."""
    HEALTHY = "HEALTHY"      # all good
    DEGRADED = "DEGRADED"    # low battery / weak motor / GPS or sensor issue - keep watching
    SUSPECT = "SUSPECT"      # missed heartbeats, not yet confirmed
    CRITICAL = "CRITICAL"    # confirmed failure, drone still talking (e.g. motor, battery)
    LOST = "LOST"            # confirmed failure, no heartbeat at all
    EXCLUDED = "EXCLUDED"    # already removed from the formation


FAILED_STATUSES = {DroneStatus.CRITICAL, DroneStatus.LOST}
WARNING_STATUSES = {DroneStatus.DEGRADED, DroneStatus.SUSPECT}


class SwarmState(str, Enum):
    """The Doctor's error-control state machine (the 'self-healing' part).

        NORMAL --abnormal telemetry--> WARNING --failure confirmed--> ERROR_CONTROL
          ^                                                               |
          |                                                     exclude failed drone
          |                                                               v
          +---- all drones in new slots ---- RECONFIGURING <---- RECOVERY_EVALUATION
                                                                          |
                                                    no safe formation --> NO_SAFE_FORMATION
    """
    NORMAL = "NORMAL"
    WARNING = "WARNING"
    ERROR_CONTROL = "ERROR_CONTROL"
    RECOVERY_EVALUATION = "RECOVERY_EVALUATION"
    RECONFIGURING = "RECONFIGURING"
    NO_SAFE_FORMATION = "NO_SAFE_FORMATION"


class DroneMode(str, Enum):
    """What a drone is physically doing (ground truth, not the Doctor's opinion)."""
    FLYING = "FLYING"          # following its formation slot
    RETURNING = "RETURNING"    # flying back to base
    LANDING = "LANDING"        # descending
    LANDED = "LANDED"
    FALLING = "FALLING"        # lost power
    CRASHED = "CRASHED"


class RecoveryAction(str, Enum):
    """What the Doctor orders a failed drone to do."""
    NONE = "NONE"                      # e.g. drone is unreachable anyway
    RETURN_TO_BASE = "RETURN_TO_BASE"
    LAND = "LAND"                      # emergency landing where it is
