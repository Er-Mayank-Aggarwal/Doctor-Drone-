"""
drone.py - one virtual worker drone (ground truth).

This class knows the REAL state of the drone (real battery, real motor
health ...). The Doctor never reads these attributes directly: it only sees
what arrives in encrypted telemetry. That separation is what makes fault
DETECTION a real problem to solve.

Motion is a simple kinematic model (point mass with speed + acceleration
limits). Good enough to test algorithms; no aerodynamics needed.
"""
import numpy as np

from .security import SecurityError
from .states import DroneMode


class Drone:
    def __init__(self, drone_id: int, position, rng, cfg):
        self.id = drone_id
        self.name = f"D{drone_id}"
        self.cfg = cfg
        self.rng = rng

        # --- physical state ---
        self.position = np.array(position, dtype=float)
        self.velocity = np.zeros(3)
        self.mode = DroneMode.FLYING

        # --- health (ground truth) ---
        self.battery = float(rng.uniform(*cfg.INITIAL_BATTERY_RANGE))
        v = cfg.BATTERY_DRAIN_VARIATION
        self.drain_rate = cfg.BATTERY_DRAIN_PER_SEC * float(rng.uniform(1 - v, 1 + v))
        self.drain_multiplier = 1.0
        self.motor_health = 1.0          # 1.0 = perfect, 0.0 = dead
        self.gps_ok = True
        self.sensor_ok = True
        self.processing_ok = True
        self.radio_ok = True
        self.powered = True

        # --- what the Doctor told us ---
        self.link = None                 # SecureLink, set by the world after the handshake
        self.formation_offset = None     # slot relative to the Doctor
        self.center = None               # Doctor position at command time
        self.center_velocity = np.zeros(3)
        self.command_time = None
        self.last_command_time = 0.0
        self.hold_position = None
        self.home_pad = None             # landing spot at base (set by world)

        self._next_telemetry = float(rng.uniform(0, cfg.TELEMETRY_INTERVAL))  # de-synchronise drones
        self.events = []                 # (kind, detail) for the logger; drained by the world

    # ------------------------------------------------------------------
    # Faults
    # ------------------------------------------------------------------
    def power_off(self):
        self.powered = False
        self.radio_ok = False
        if self.mode not in (DroneMode.LANDED, DroneMode.CRASHED):
            self.mode = DroneMode.FALLING

    @property
    def is_airborne(self):
        return self.mode in (DroneMode.FLYING, DroneMode.RETURNING, DroneMode.LANDING)

    # ------------------------------------------------------------------
    # Commands from the Doctor
    # ------------------------------------------------------------------
    def handle_packet(self, packet: dict, now: float):
        try:
            msg = self.link.open(packet)
        except SecurityError as err:
            self.events.append(("DRONE_REJECTED_PACKET", f"{err.kind}: {err}"))
            return

        if msg["type"] == "FORMATION" and self.mode == DroneMode.FLYING:
            self.formation_offset = np.array(msg["offset"])
            self.center = np.array(msg["center"])
            self.center_velocity = np.array(msg["center_velocity"])
            self.command_time = now
            self.last_command_time = now
            self.hold_position = None
        elif msg["type"] == "RETURN_TO_BASE" and self.is_airborne:
            self.mode = DroneMode.RETURNING
            self.events.append(("MODE", "RETURNING (ordered by Doctor)"))
        elif msg["type"] == "LAND" and self.is_airborne:
            self.mode = DroneMode.LANDING
            self.events.append(("MODE", "EMERGENCY LANDING (ordered by Doctor)"))

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    def telemetry_due(self, now: float) -> bool:
        if now >= self._next_telemetry:
            self._next_telemetry = now + self.cfg.TELEMETRY_INTERVAL
            return self.powered
        return False

    def make_report(self, now: float) -> dict:
        """The health report a drone sends. Only plain JSON types."""
        return {
            "type": "TELEMETRY",
            "t": round(now, 3),
            "battery": round(self.battery, 2),
            "motor": round(self.motor_health, 3),
            "gps_ok": self.gps_ok,
            "sensor_ok": self.sensor_ok,
            "processing_ok": self.processing_ok,
            # without GPS the drone does not know where it is
            "position": [round(float(c), 3) for c in self.position] if self.gps_ok else None,
            "mode": self.mode.value,
        }

    # ------------------------------------------------------------------
    # Physics step
    # ------------------------------------------------------------------
    def update(self, now: float, dt: float):
        cfg = self.cfg

        if self.mode == DroneMode.FALLING:
            self.velocity[1] -= cfg.GRAVITY * dt
            self.position += self.velocity * dt
            if self.position[1] <= 0:
                self.position[1] = 0
                self.velocity[:] = 0
                self.mode = DroneMode.CRASHED
                self.events.append(("MODE", "CRASHED"))
            return
        if self.mode in (DroneMode.LANDED, DroneMode.CRASHED):
            return

        # battery: weak motors work harder -> drain faster (unless infinite battery is enabled)
        if not getattr(cfg, "INFINITE_BATTERY", False) or self.drain_multiplier > 1.0:
            drain = self.drain_rate * self.drain_multiplier * (1 + (1 - self.motor_health))
            self.battery = max(0.0, self.battery - drain * dt)
            if self.battery <= 0:
                self.events.append(("MODE", "BATTERY EMPTY - power lost"))
                self.power_off()
                return

        target, feed_forward, speed_limit = self._choose_target(now)
        self._move_towards(target, feed_forward, speed_limit, dt)

    def _choose_target(self, now):
        cfg = self.cfg
        max_speed = cfg.MAX_SPEED * max(self.motor_health, 0.3)

        if self.mode == DroneMode.FLYING:
            # lost link? -> hover, and after a while fly home on our own
            if now - self.last_command_time > cfg.LOST_LINK_TIMEOUT:
                self.mode = DroneMode.RETURNING
                self.events.append(("MODE", "LOST LINK - returning to base autonomously"))
            elif self.center is not None and now - self.command_time < 3 * cfg.COMMAND_INTERVAL:
                age = now - self.command_time
                center_now = self.center + self.center_velocity * age
                return center_now + self.formation_offset, self.center_velocity, max_speed
            else:
                if self.hold_position is None:
                    self.hold_position = self.position.copy()
                return self.hold_position, np.zeros(3), max_speed

        if self.mode == DroneMode.RETURNING:
            above_pad = self.home_pad + np.array([0, cfg.CRUISE_ALTITUDE, 0])
            if np.linalg.norm(above_pad - self.position) < cfg.ARRIVAL_TOLERANCE:
                self.mode = DroneMode.LANDING
            return above_pad, np.zeros(3), max_speed

        # LANDING: straight down, slowly
        ground = np.array([self.position[0], 0.0, self.position[2]])
        if self.position[1] <= 0.05:
            self.position[1] = 0
            self.velocity[:] = 0
            self.mode = DroneMode.LANDED
            self.events.append(("MODE", "LANDED"))
        return ground, np.zeros(3), min(max_speed, 1.5)

    def _move_towards(self, target, feed_forward, speed_limit, dt):
        cfg = self.cfg
        desired = feed_forward + cfg.POSITION_GAIN * (target - self.position)
        speed = np.linalg.norm(desired)
        if speed > speed_limit:
            desired *= speed_limit / speed
        self.velocity += (desired - self.velocity) * min(1.0, cfg.ACCELERATION * dt)
        self.position += self.velocity * dt
        self.position[1] = max(self.position[1], 0.0)
