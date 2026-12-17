"""
Quick checks that the core still works after you change something.
Run:  python -m pytest -q      (or the Testing tab in VS Code)
"""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from core import algorithms  # noqa: E402
from core.security import Identity, SecureLink, SecurityError, establish_session  # noqa: E402
from core.states import DroneStatus, SwarmState  # noqa: E402
from core.world import SwarmWorld  # noqa: E402

GOOD = {"battery": 90.0, "motor": 1.0, "gps_ok": True, "sensor_ok": True,
        "processing_ok": True, "position": [0, 6, 0], "mode": "FLYING"}


def make_links():
    drone, doctor = Identity("D1"), Identity("DOCTOR")
    return establish_session(drone, doctor, {"D1": drone.public_key}, doctor.public_key)


# ---------------- security ----------------
def test_encrypt_decrypt_roundtrip():
    drone_link, doctor_link = make_links()
    assert doctor_link.open(drone_link.seal({"battery": 77})) == {"battery": 77}
    assert drone_link.open(doctor_link.seal({"type": "LAND"})) == {"type": "LAND"}


def test_tampered_packet_rejected():
    drone_link, doctor_link = make_links()
    pkt = drone_link.seal({"battery": 77})
    ct = bytearray(pkt["ciphertext"]); ct[0] ^= 1; pkt["ciphertext"] = bytes(ct)
    with pytest.raises(SecurityError) as e:
        doctor_link.open(pkt)
    assert e.value.kind == "AUTH_FAIL"


def test_replay_rejected():
    drone_link, doctor_link = make_links()
    pkt = drone_link.seal({"battery": 77})
    doctor_link.open(copy.deepcopy(pkt))
    with pytest.raises(SecurityError) as e:
        doctor_link.open(pkt)
    assert e.value.kind == "REPLAY"


def test_spoofed_packet_rejected():
    _, doctor_link = make_links()
    fake = SecureLink("D1", "DOCTOR", os.urandom(32), os.urandom(32))
    with pytest.raises(SecurityError):
        doctor_link.open(fake.seal({"battery": 100}))


def test_unregistered_drone_cannot_handshake():
    with pytest.raises(SecurityError):
        establish_session(Identity("EVIL"), Identity("DOCTOR"), {}, None)


# ---------------- algorithms ----------------
def test_classify_rules():
    assert algorithms.classify_drone(GOOD, 0.1, 95, config)[0] == DroneStatus.HEALTHY
    assert algorithms.classify_drone({**GOOD, "battery": 20}, 0.1, 80, config)[0] == DroneStatus.DEGRADED
    assert algorithms.classify_drone({**GOOD, "motor": 0.2}, 0.1, 60, config)[0] == DroneStatus.CRITICAL
    assert algorithms.classify_drone(GOOD, config.HEARTBEAT_TIMEOUT + 0.1, 90, config)[0] == DroneStatus.SUSPECT
    assert algorithms.classify_drone(GOOD, config.CONFIRM_TIMEOUT + 0.1, 90, config)[0] == DroneStatus.LOST


def test_health_score_range():
    assert 0 <= algorithms.compute_health_score(GOOD, 0, config) <= 100
    assert algorithms.compute_health_score(None, 0, config) == 0


def test_formation_has_one_slot_per_drone():
    plan = algorithms.plan_formation([1, 2, 5, 7], config)
    assert set(plan) == {1, 2, 5, 7}
    assert algorithms.plan_formation([1], config) is None


# ---------------- whole system ----------------
def test_comm_loss_is_detected_and_swarm_recovers():
    world = SwarmWorld(config, log=False)
    world.run(5.0)
    world.faults.apply(3, "comm_loss")
    world.run(25.0)
    assert 3 in world.doctor.excluded
    assert world.fault_records[0]["detected"] is not None
    assert world.fault_records[0]["detected"] < config.CONFIRM_TIMEOUT + 1.0
    assert world.doctor.state == SwarmState.NORMAL
    assert len(world.doctor.active) == config.NUM_WORKER_DRONES - 1


def test_no_false_failures_without_faults():
    world = SwarmWorld(config, log=False)
    world.run(60.0)
    assert world.false_failures == 0
    assert len(world.doctor.active) == config.NUM_WORKER_DRONES


def test_infinite_battery_keeps_drones_airborne():
    import types
    cfg = types.SimpleNamespace(**{k: getattr(config, k) for k in dir(config) if k.isupper()})
    cfg.INFINITE_BATTERY = True
    world = SwarmWorld(cfg, log=False)
    initial = {i: d.battery for i, d in world.workers.items()}
    world.run(250.0)
    assert len(world.doctor.active) == cfg.NUM_WORKER_DRONES
    for i, d in world.workers.items():
        assert d.battery == initial[i]
    # Explicit battery_leak fault still drains even when INFINITE_BATTERY is True
    world.faults.apply(1, "battery_leak")
    world.run(260.0)
    assert world.workers[1].battery < initial[1]
