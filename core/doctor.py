"""
doctor.py - the Doctor Drone: health monitoring, fault detection, error
control state machine and formation recovery.

The Doctor flies the mission route; the workers keep formation around it.
All decisions are delegated to core/algorithms.py so the logic you want
to research lives in one file.

(Assumption for this project: the Doctor itself does not fail.)
"""
from dataclasses import dataclass, field

import numpy as np

from . import algorithms
from .drone import Drone
from .security import Identity, SecurityError
from .states import (FAILED_STATUSES, WARNING_STATUSES, DroneStatus,
                     RecoveryAction, SwarmState)

DOCTOR_NAME = "DOCTOR"


@dataclass
class HealthRecord:
    """The Doctor's health database entry for one drone."""
    drone_id: int
    last_report: dict = None
    last_seen: float = 0.0
    score: float = 100.0
    status: DroneStatus = DroneStatus.HEALTHY
    reason: str = "ok"
    packets_ok: int = 0
    auth_failures: int = 0
    replays_blocked: int = 0
    history: list = field(default_factory=list)   # (t, score) - handy for trend-based algorithms


class DoctorDrone(Drone):
    def __init__(self, position, worker_ids, rng, cfg, event_callback):
        super().__init__(0, position, rng, cfg)
        self.name = DOCTOR_NAME
        self.battery = 100.0
        self.identity = Identity(DOCTOR_NAME)
        self.registry = {}             # drone name -> public key (provisioned before flight)
        self.links = {}                # drone id -> SecureLink
        self.name_to_id = {}
        self._emit = event_callback    # function(kind, drone_name, detail)

        self.records = {i: HealthRecord(i) for i in worker_ids}
        self.active = set(worker_ids)  # drones currently in the formation
        self.excluded = {}             # id -> reason
        self.offsets = algorithms.plan_formation(sorted(self.active), cfg)

        self.state = SwarmState.NORMAL
        self.state_since = 0.0
        self.recovery_started = None
        self.security = {"ok": 0, "AUTH_FAIL": 0, "REPLAY": 0, "UNKNOWN_SENDER": 0}

        self._waypoint = 1
        self._next_command = 0.0

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------
    def register(self, drone_id, drone_name, public_key, link):
        self.registry[drone_name] = public_key
        self.name_to_id[drone_name] = drone_id
        self.links[drone_id] = link

    # ------------------------------------------------------------------
    # Doctor's own flight: follow the mission waypoints
    # ------------------------------------------------------------------
    def update(self, now, dt):
        cfg = self.cfg
        if not cfg.SWARM_MOVES:
            self.velocity[:] = 0
            return
        x, z = cfg.MISSION_WAYPOINTS[self._waypoint]
        target = np.array([x, cfg.CRUISE_ALTITUDE, z], dtype=float)
        delta = target - self.position
        dist = np.linalg.norm(delta)
        if dist < 0.3:
            self._waypoint = (self._waypoint + 1) % len(cfg.MISSION_WAYPOINTS)
        desired = delta / dist * cfg.DOCTOR_SPEED if dist > 1e-6 else np.zeros(3)
        self.velocity += (desired - self.velocity) * min(1.0, 2.0 * dt)
        self.position += self.velocity * dt

    # ------------------------------------------------------------------
    # 1) Receive telemetry
    # ------------------------------------------------------------------
    def receive(self, packet, now):
        drone_id = self.name_to_id.get(packet.get("src"))
        if drone_id is None:
            self.security["UNKNOWN_SENDER"] += 1
            self._emit("SECURITY", packet.get("src"), "UNKNOWN_SENDER: not a registered drone")
            return
        record = self.records[drone_id]
        try:
            report = self.links[drone_id].open(packet)
        except SecurityError as err:
            self.security[err.kind] += 1
            if err.kind == "REPLAY":
                record.replays_blocked += 1
            else:
                record.auth_failures += 1
            self._emit("SECURITY", packet["src"], f"{err.kind}: {err} -> packet rejected")
            return
        self.security["ok"] += 1
        record.last_report = report
        record.last_seen = now
        record.packets_ok += 1

    # ------------------------------------------------------------------
    # 2) Evaluate health + run the state machine. Returns packets to send.
    # ------------------------------------------------------------------
    def evaluate(self, now):
        cfg = self.cfg
        newly_failed = []

        for drone_id, rec in self.records.items():
            if drone_id in self.excluded:
                continue
            age = now - rec.last_seen
            score = algorithms.compute_health_score(rec.last_report, age, cfg)
            status, reason = algorithms.classify_drone(rec.last_report, age, score, cfg)
            if status != rec.status:
                self._emit("STATUS_CHANGE", f"D{drone_id}",
                           f"{rec.status.value} -> {status.value} ({reason})")
            rec.score, rec.status, rec.reason = score, status, reason
            if len(rec.history) == 0 or now - rec.history[-1][0] >= 1.0:
                rec.history.append((now, score))
            if status in FAILED_STATUSES:
                newly_failed.append(drone_id)

        outgoing = self._state_machine(now, newly_failed)

        if now >= self._next_command:
            self._next_command = now + cfg.COMMAND_INTERVAL
            outgoing += self._formation_commands(now)
        return outgoing

    def _set_state(self, new_state, now, why=""):
        if new_state != self.state:
            self._emit("SWARM_STATE", DOCTOR_NAME, f"{self.state.value} -> {new_state.value} {why}".strip())
            self.state = new_state
            self.state_since = now

    def _state_machine(self, now, newly_failed):
        cfg = self.cfg
        out = []
        any_warning = any(self.records[i].status in WARNING_STATUSES for i in self.active)

        if newly_failed:
            # ---------------- ERROR CONTROL ----------------
            self._set_state(SwarmState.ERROR_CONTROL, now)
            for drone_id in newly_failed:
                rec = self.records[drone_id]
                action = algorithms.choose_recovery_action(rec.status, rec.reason, rec.last_report, cfg)
                self._emit("FAILURE_DETECTED", f"D{drone_id}",
                           f"{rec.status.value}: {rec.reason} | action={action.value}")
                self.active.discard(drone_id)
                self.excluded[drone_id] = rec.reason
                rec.status = DroneStatus.EXCLUDED
                if action != RecoveryAction.NONE:
                    out.append(self.links[drone_id].seal({"type": action.value, "t": now}))
            return out

        if self.state == SwarmState.ERROR_CONTROL:
            self._set_state(SwarmState.RECOVERY_EVALUATION, now)

        elif self.state == SwarmState.RECOVERY_EVALUATION:
            plan = algorithms.plan_formation(sorted(self.active), cfg, current_offsets=self.offsets)
            if plan is None:
                self._set_state(SwarmState.NO_SAFE_FORMATION, now, "- mission aborted, all drones home")
                for drone_id in list(self.active):
                    out.append(self.links[drone_id].seal({"type": "RETURN_TO_BASE", "t": now}))
                    self.excluded[drone_id] = "mission aborted"
                    self.records[drone_id].status = DroneStatus.EXCLUDED
                self.active.clear()
            else:
                self.offsets = plan
                self.recovery_started = now
                self._set_state(SwarmState.RECONFIGURING, now, f"- {len(plan)} drones get new slots")

        elif self.state == SwarmState.RECONFIGURING:
            done = self._formation_reached()
            timed_out = now - self.recovery_started > 30.0
            if done or timed_out:
                took = now - self.recovery_started
                self._emit("RECOVERY_COMPLETE", DOCTOR_NAME,
                           f"formation restored in {took:.1f}s" + (" (timeout)" if timed_out else ""))
                self._set_state(SwarmState.WARNING if any_warning else SwarmState.NORMAL, now)

        elif self.state == SwarmState.NORMAL and any_warning:
            self._set_state(SwarmState.WARNING, now)

        elif self.state == SwarmState.WARNING and not any_warning:
            self._set_state(SwarmState.NORMAL, now)

        return out

    def _formation_reached(self):
        """Uses REPORTED positions only (the Doctor has no ground truth)."""
        cfg = self.cfg
        tolerance = cfg.ARRIVAL_TOLERANCE + cfg.DOCTOR_SPEED * cfg.TELEMETRY_INTERVAL
        for drone_id in self.active:
            report = self.records[drone_id].last_report
            if report is None or report["position"] is None:
                continue                      # no GPS -> cannot check, don't block recovery
            slot = self.position + np.array(self.offsets[drone_id])
            if np.linalg.norm(np.array(report["position"]) - slot) > tolerance:
                return False
        return True

    def _formation_commands(self, now):
        packets = []
        for drone_id in self.active:
            packets.append(self.links[drone_id].seal({
                "type": "FORMATION",
                "t": now,
                "offset": [float(v) for v in self.offsets[drone_id]],
                "center": [float(v) for v in self.position],
                "center_velocity": [float(v) for v in self.velocity],
            }))
        return packets
