"""
faults.py - fault injection and attack simulation.

Every injected fault is recorded with its time (ground truth), so the world
can measure how long the Doctor needed to notice it (detection latency).
"""
import copy
import os

from .security import SecureLink

FAULTS = {
    "comm_loss":     "radio dies (drone keeps flying, sends nothing)",
    "battery_leak":  "battery drains very fast",
    "motor_failure": "motor health drops to 0.25",
    "motor_warning": "motor health drops to 0.60",
    "gps_loss":      "GPS stops working",
    "sensor_fault":  "sensor reports invalid",
    "power_loss":    "total power loss - drone falls",
}
ATTACKS = {
    "tamper": "attacker flips a byte in the drone's next packet",
    "replay": "attacker re-sends an old recorded packet",
    "spoof":  "attacker sends a fake 'all healthy' report in the drone's name",
}


class FaultInjector:
    def __init__(self, world):
        self.world = world

    def apply(self, drone_id: int, kind: str) -> bool:
        w = self.world
        drone = w.workers.get(drone_id)
        if drone is None:
            return False

        if kind in FAULTS:
            if kind == "comm_loss":
                drone.radio_ok = False
            elif kind == "battery_leak":
                drone.drain_multiplier = w.cfg.BATTERY_FAULT_MULTIPLIER
            elif kind == "motor_failure":
                drone.motor_health = 0.25
            elif kind == "motor_warning":
                drone.motor_health = min(drone.motor_health, 0.6)
            elif kind == "gps_loss":
                drone.gps_ok = False
            elif kind == "sensor_fault":
                drone.sensor_ok = False
            elif kind == "power_loss":
                drone.power_off()
            w.record_fault(drone_id, kind, FAULTS[kind])
            return True

        if kind in ATTACKS:
            net = w.network
            if kind == "tamper":
                net.tamper_next.add(drone.name)
            elif kind == "replay":
                old = net.captured.get(drone.name)
                if old is None:
                    return False
                net.inject(copy.deepcopy(old))
            elif kind == "spoof":
                # The attacker does not have the session key -> uses a random one.
                fake = SecureLink(drone.name, "DOCTOR", os.urandom(32), os.urandom(32))
                fake.tx_counter = 10 ** 6
                report = drone.make_report(w.time)
                report.update(battery=100.0, motor=1.0, gps_ok=True, sensor_ok=True)
                net.inject(fake.seal(report))
            w.log("ATTACK", drone.name, f"{kind}: {ATTACKS[kind]}")
            return True

        raise ValueError(f"unknown fault/attack '{kind}'")

    def random_step(self, dt: float):
        cfg = self.world.cfg
        if not cfg.RANDOM_FAULTS_ENABLED:
            return
        rng = self.world.rng
        for drone_id, drone in self.world.workers.items():
            if not drone.is_airborne:
                continue
            for kind, rate in cfg.RANDOM_FAULT_RATES.items():
                if rng.random() < rate * dt:
                    self.apply(drone_id, kind)
