"""
world.py - SwarmWorld ties everything together and advances time.

It has NO graphics code, so the same simulation runs:
  - inside the 3D viewer (main.py), and
  - headless and much faster for experiments (run_headless.py).

One step (config.SIM_DT seconds):
  1. random faults
  2. each drone: read commands -> move -> maybe send encrypted telemetry
  3. Doctor: fly -> read telemetry -> evaluate health -> state machine -> send commands
  4. logging + metrics
"""
from collections import deque

import numpy as np

from .doctor import DOCTOR_NAME, DoctorDrone
from .drone import Drone
from .faults import FaultInjector
from .logger import EventLogger
from .network import Network
from .security import Identity, establish_session
from .states import DroneMode, DroneStatus


class SwarmWorld:
    def __init__(self, cfg, log=True, run_name=None):
        self.cfg = cfg
        self.rng = np.random.default_rng(cfg.RANDOM_SEED)
        self.time = 0.0
        self.recent_events = deque(maxlen=500)
        self.fault_records = []          # ground-truth faults + how fast they were noticed
        self.false_alarms = 0            # SUSPECT although the drone was fine
        self.false_failures = 0          # declared failed although it was fine
        self._next_telemetry_log = 0.0
        self._last_logged_state = None

        settings = {k: getattr(cfg, k) for k in dir(cfg) if k.isupper()}
        self.logger = EventLogger(cfg.LOG_DIR, run_name, settings) if log else None

        # --- create drones ------------------------------------------------
        worker_ids = list(range(1, cfg.NUM_WORKER_DRONES + 1))
        start = np.array([cfg.MISSION_WAYPOINTS[0][0], cfg.CRUISE_ALTITUDE, cfg.MISSION_WAYPOINTS[0][1]], float)
        self.doctor = DoctorDrone(start, worker_ids, self.rng, cfg, self._on_doctor_event)
        self.workers = {}
        base = np.array(cfg.BASE_POSITION, float)
        cols = int(np.ceil(np.sqrt(len(worker_ids))))
        for k, drone_id in enumerate(worker_ids):
            drone = Drone(drone_id, start + np.array(self.doctor.offsets[drone_id]), self.rng, cfg)
            drone.home_pad = base + np.array([(k % cols) * cfg.BASE_PAD_SPACING, 0,
                                              (k // cols) * cfg.BASE_PAD_SPACING])
            self.workers[drone_id] = drone

        # --- security: provision identities, run the handshake ---------------
        for drone_id, drone in self.workers.items():
            identity = Identity(drone.name)
            self.doctor.registry[drone.name] = identity.public_key      # provisioning
            drone_link, doctor_link = establish_session(
                identity, self.doctor.identity, self.doctor.registry, self.doctor.identity.public_key)
            drone.link = drone_link
            self.doctor.register(drone_id, drone.name, identity.public_key, doctor_link)
            self.log("SESSION_ESTABLISHED", drone.name, "ECDH + ECDSA handshake ok, AES-256-GCM keys derived")

        # --- network + faults -------------------------------------------------
        self.network = Network(self.rng, cfg.PACKET_LOSS_PROBABILITY, self._is_reachable)
        self.faults = FaultInjector(self)
        self.log("SWARM_STATE", DOCTOR_NAME, f"simulation started with {len(self.workers)} drones")

    # ------------------------------------------------------------------
    def _is_reachable(self, name):
        if name == DOCTOR_NAME:
            return True
        drone = self.workers[int(name[1:])]
        return drone.radio_ok and drone.powered

    def log(self, kind, drone, detail):
        self.recent_events.append((self.time, kind, drone, detail))
        if self.logger:
            self.logger.event(self.time, kind, drone, detail)

    # ------------------------------------------------------------------
    # Ground truth + metrics
    # ------------------------------------------------------------------
    def record_fault(self, drone_id, kind, description):
        self.fault_records.append({"drone": drone_id, "fault": kind, "t": self.time,
                                   "first_warning": None, "detected": None})
        self.log("FAULT_INJECTED", f"D{drone_id}", f"{kind}: {description}")

    def _open_faults(self, drone_id):
        return [r for r in self.fault_records if r["drone"] == drone_id]

    def _truly_failed(self, drone_id):
        d, c = self.workers[drone_id], self.cfg
        return (not d.radio_ok or not d.powered or d.battery < c.BATTERY_CRITICAL
                or d.motor_health < c.MOTOR_CRITICAL or d.mode != DroneMode.FLYING)

    def _on_doctor_event(self, kind, drone, detail):
        drone_id = int(drone[1:]) if drone and drone.startswith("D") and drone[1:].isdigit() else None
        if drone_id is not None and kind == "STATUS_CHANGE" and not detail.split("-> ")[1].startswith("HEALTHY"):
            faults = self._open_faults(drone_id)
            for r in faults:
                if r["first_warning"] is None:
                    r["first_warning"] = self.time - r["t"]
            if not faults and "SUSPECT" in detail:
                self.false_alarms += 1
        if drone_id is not None and kind == "FAILURE_DETECTED":
            latencies = []
            for r in self._open_faults(drone_id):
                if r["detected"] is None:
                    r["detected"] = self.time - r["t"]
                    latencies.append(f"{r['fault']} detected after {r['detected']:.2f}s")
            if latencies:
                detail += " | " + "; ".join(latencies)
            if not self._truly_failed(drone_id):
                self.false_failures += 1
                detail += " | FALSE POSITIVE"
        self.log(kind, drone, detail)

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    def step(self, dt=None):
        dt = dt or self.cfg.SIM_DT
        self.time += dt
        now = self.time

        self.faults.random_step(dt)

        for drone in self.workers.values():
            for packet in self.network.receive_all(drone.name):
                drone.handle_packet(packet, now)
            drone.update(now, dt)
            for kind, detail in drone.events:
                self.log(kind, drone.name, detail)
            drone.events.clear()
            if drone.telemetry_due(now):
                self.network.send(drone.link.seal(drone.make_report(now)))

        self.doctor.update(now, dt)
        for packet in self.network.receive_all(DOCTOR_NAME):
            self.doctor.receive(packet, now)
        for packet in self.doctor.evaluate(now):
            self.network.send(packet)

        if self.logger and self.doctor.state != self._last_logged_state:   # log every state change
            self._last_logged_state = self.doctor.state
            self.logger.swarm(now, self.doctor.state.value, len(self.doctor.active))

        if self.logger and now >= self._next_telemetry_log:
            self._next_telemetry_log = now + self.cfg.TELEMETRY_LOG_INTERVAL
            for drone_id, drone in self.workers.items():
                rec = self.doctor.records[drone_id]
                if rec.last_report is None:
                    continue
                self.logger.telemetry(now, drone.name, drone.battery, drone.motor_health,
                                      rec.score, rec.status.value, drone.mode.value, drone.position)
            self.logger.swarm(now, self.doctor.state.value, len(self.doctor.active))
            self.logger.flush()

    def run(self, duration, scenario=(), on_step=None):
        """Run without graphics. scenario = [(time, drone_id, fault_or_attack), ...]"""
        pending = sorted(scenario)
        while self.time < duration:
            while pending and pending[0][0] <= self.time:
                _, drone_id, kind = pending.pop(0)
                self.faults.apply(drone_id, kind)
            self.step()
            if on_step:
                on_step(self)

    # ------------------------------------------------------------------
    def summary(self):
        detections = [r["detected"] for r in self.fault_records if r["detected"] is not None]
        return {
            "sim_time_s": round(self.time, 1),
            "faults_injected": len(self.fault_records),
            "faults_confirmed": len(detections),
            "mean_detection_latency_s": round(float(np.mean(detections)), 2) if detections else None,
            "false_alarms(SUSPECT)": self.false_alarms,
            "false_failures": self.false_failures,
            "active_drones": len(self.doctor.active),
            "swarm_state": self.doctor.state.value,
            "security": dict(self.doctor.security),
            "network": dict(self.network.stats),
        }

    def close(self):
        if not self.logger:
            return
        for r in self.fault_records:
            self.logger.metric(f"D{r['drone']}", r["fault"], r["t"], r["first_warning"], r["detected"])
        self.logger.close()
        self.logger = None
