"""
Test cases TC01-TC21 documented in the project report (Chapter 4, Table 4.x).
Run:  python -m pytest -v tests/test_report_cases.py
"""
import copy
import math
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from core import algorithms  # noqa: E402
from core.security import (Identity, SecureLink, SecurityError,  # noqa: E402
                           _derive_keys, establish_session)
from core.states import DroneMode, DroneStatus, RecoveryAction, SwarmState  # noqa: E402
from core.world import SwarmWorld  # noqa: E402

GOOD = {"battery": 90.0, "motor": 1.0, "gps_ok": True, "sensor_ok": True,
        "processing_ok": True, "position": [0, 6, 0], "mode": "FLYING"}


def cfg_copy(**overrides):
    """Independent copy of config so a test can change values safely."""
    c = types.SimpleNamespace(**{k: copy.deepcopy(getattr(config, k)) for k in dir(config) if k.isupper()})
    for k, v in overrides.items():
        setattr(c, k, v)
    return c


def links():
    drone, doctor = Identity("D1"), Identity("DOCTOR")
    return establish_session(drone, doctor, {"D1": drone.public_key}, doctor.public_key)


def swarm_states(world):
    return [d for (_, kind, _, d) in world.recent_events if kind == "SWARM_STATE"]


# --------------------------------------------------------------------------- health / detection
def test_TC01_normal_operation():
    w = SwarmWorld(cfg_copy(), log=False)
    w.run(60.0)
    assert w.false_failures == 0
    assert len(w.doctor.active) == config.NUM_WORKER_DRONES
    assert all(r.status == DroneStatus.HEALTHY for r in w.doctor.records.values())


def test_TC02_health_score_calculation():
    # 0.30*0.90 + 0.30*1 + 0.10 + 0.10 + 0.05 + 0.15*(1 - 0/4) = 0.97
    assert algorithms.compute_health_score(GOOD, 0.0, config) == pytest.approx(97.0)
    # stale by 2 s: freshness 0.5 -> 97.0 - 7.5
    assert algorithms.compute_health_score(GOOD, 2.0, config) == pytest.approx(89.5)


def test_TC03_low_battery_warning_and_critical():
    assert algorithms.classify_drone({**GOOD, "battery": 25}, 0.1, 0, config)[0] == DroneStatus.DEGRADED
    assert algorithms.classify_drone({**GOOD, "battery": 10}, 0.1, 0, config)[0] == DroneStatus.CRITICAL


def test_TC04_heartbeat_timeout():
    status, reason = algorithms.classify_drone(GOOD, config.CONFIRM_TIMEOUT + 0.5, 0, config)
    assert status == DroneStatus.LOST and "heartbeat" in reason


def test_TC05_delayed_heartbeat_recovers_without_false_failure():
    w = SwarmWorld(cfg_copy(PACKET_LOSS_PROBABILITY=0.0), log=False)
    w.run(5.0)
    w.workers[4].radio_ok = False          # radio silent for 2.5 s (> HEARTBEAT, < CONFIRM)
    w.run(7.5)
    assert w.doctor.records[4].status == DroneStatus.SUSPECT
    w.workers[4].radio_ok = True
    w.run(10.0)
    assert w.doctor.records[4].status == DroneStatus.HEALTHY
    assert 4 in w.doctor.active


def test_TC06_motor_fault_emergency_landing():
    w = SwarmWorld(cfg_copy(), log=False)
    w.run(5.0)
    w.faults.apply(6, "motor_failure")
    w.run(30.0)
    assert 6 in w.doctor.excluded and "motor" in w.doctor.excluded[6]
    assert w.workers[6].mode == DroneMode.LANDED


def test_TC07_sensor_fault():
    status, reason = algorithms.classify_drone({**GOOD, "sensor_ok": False}, 0.1, 0, config)
    assert status == DroneStatus.DEGRADED and "sensor" in reason


def test_TC08_gps_unavailability():
    w = SwarmWorld(cfg_copy(), log=False)
    w.run(5.0)
    w.faults.apply(4, "gps_loss")
    w.run(8.0)
    rec = w.doctor.records[4]
    assert rec.status == DroneStatus.DEGRADED and rec.last_report["position"] is None
    assert 4 in w.doctor.active


def test_TC09_communication_loss():
    w = SwarmWorld(cfg_copy(), log=False)
    w.run(5.0)
    w.faults.apply(3, "comm_loss")
    w.run(15.0)
    assert 3 in w.doctor.excluded
    assert w.fault_records[0]["detected"] <= config.CONFIRM_TIMEOUT + 1.0


def test_TC10_invalid_telemetry_rejected():
    w = SwarmWorld(cfg_copy(), log=False)
    w.run(2.0)
    pkt = w.workers[2].link.seal(w.workers[2].make_report(w.time))
    pkt["ciphertext"] = pkt["ciphertext"][:-4]                 # truncated / malformed
    w.doctor.receive(pkt, w.time)
    w.doctor.receive({"src": "D99", "dst": "DOCTOR", "counter": 1,
                      "nonce": os.urandom(12), "ciphertext": b"x" * 40}, w.time)
    assert w.doctor.security["AUTH_FAIL"] == 1
    assert w.doctor.security["UNKNOWN_SENDER"] == 1


# --------------------------------------------------------------------------- cryptography
def test_TC11_ecdsa_signature_verification():
    ident = Identity("D1")
    sig = ident.sign(b"HELLO")
    Identity.verify(ident.public_key, sig, b"HELLO")        # no exception = valid


def test_TC12_invalid_signature_rejected():
    ident, other = Identity("D1"), Identity("EVIL")
    with pytest.raises(SecurityError) as e:
        Identity.verify(ident.public_key, ident.sign(b"HELLO"), b"HELLO!")
    assert e.value.kind == "BAD_SIGNATURE"
    with pytest.raises(SecurityError):                       # registered key does not match signer
        establish_session(other, Identity("DOCTOR"), {"EVIL": ident.public_key}, None)


def test_TC13_ecdh_shared_secret_agreement():
    drone_link, doctor_link = links()
    assert doctor_link.open(drone_link.seal({"m": 1})) == {"m": 1}
    assert drone_link.open(doctor_link.seal({"m": 2})) == {"m": 2}


def test_TC14_hkdf_key_derivation():
    up1, down1 = _derive_keys(b"s" * 32, b"transcript")
    up2, down2 = _derive_keys(b"s" * 32, b"transcript")
    up3, _ = _derive_keys(b"s" * 32, b"other")
    assert len(up1) == len(down1) == 32
    assert (up1, down1) == (up2, down2) and up1 != down1 and up1 != up3


def test_TC15_aes_gcm_encrypt_decrypt():
    drone_link, doctor_link = links()
    pkt = drone_link.seal({"battery": 77.5})
    assert b"77.5" not in pkt["ciphertext"] and len(pkt["nonce"]) == 12
    assert doctor_link.open(pkt) == {"battery": 77.5}


def test_TC16_authentication_tag_failure():
    drone_link, doctor_link = links()
    pkt = drone_link.seal({"battery": 77})
    forged_header = dict(pkt, counter=pkt["counter"] + 5)    # AAD changed, ciphertext untouched
    with pytest.raises(SecurityError) as e:
        doctor_link.open(forged_header)
    assert e.value.kind == "AUTH_FAIL"
    spoof = SecureLink("D1", "DOCTOR", os.urandom(32), os.urandom(32)).seal({"battery": 100})
    with pytest.raises(SecurityError):
        doctor_link.open(spoof)


def test_TC17_replay_rejected():
    drone_link, doctor_link = links()
    p1, p2 = drone_link.seal({"n": 1}), drone_link.seal({"n": 2})
    doctor_link.open(copy.deepcopy(p1))
    doctor_link.open(copy.deepcopy(p2))
    for old in (p1, p2):
        with pytest.raises(SecurityError) as e:
            doctor_link.open(old)
        assert e.value.kind == "REPLAY"


# --------------------------------------------------------------------------- error control / recovery
def test_TC18_error_control_state_transitions():
    w = SwarmWorld(cfg_copy(PACKET_LOSS_PROBABILITY=0.0), log=False)
    w.run(5.0)
    w.faults.apply(3, "comm_loss")
    w.run(25.0)
    seq = [s.split(" ")[2] for s in swarm_states(w) if "->" in s]
    assert seq[:5] == ["WARNING", "ERROR_CONTROL", "RECOVERY_EVALUATION", "RECONFIGURING", "NORMAL"]


def test_TC19_drone_unavailability_power_loss():
    w = SwarmWorld(cfg_copy(), log=False)
    w.run(5.0)
    w.faults.apply(8, "power_loss")
    w.run(15.0)
    assert w.workers[8].mode == DroneMode.CRASHED
    assert 8 in w.doctor.excluded and w.doctor.records[8].status == DroneStatus.EXCLUDED


def test_TC20_formation_reconfiguration():
    w = SwarmWorld(cfg_copy(), log=False)
    w.run(5.0)
    w.faults.apply(3, "comm_loss")
    w.run(25.0)
    offs = w.doctor.offsets
    assert set(offs) == set(w.doctor.active) and len(offs) == config.NUM_WORKER_DRONES - 1
    for v in offs.values():
        assert math.hypot(v[0], v[2]) == pytest.approx(config.FORMATION_RADIUS)
    pts = list(offs.values())
    gaps = [math.dist(pts[i], pts[j]) for i in range(len(pts)) for j in range(i + 1, len(pts))]
    expected = 2 * config.FORMATION_RADIUS * math.sin(math.pi / len(pts))
    assert min(gaps) == pytest.approx(expected)


def test_TC21_no_feasible_recovery_safe_fallback():
    w = SwarmWorld(cfg_copy(NUM_WORKER_DRONES=2, PACKET_LOSS_PROBABILITY=0.0), log=False)
    w.run(5.0)
    w.faults.apply(1, "power_loss")
    w.run(25.0)
    assert w.doctor.state == SwarmState.NO_SAFE_FORMATION
    assert len(w.doctor.active) == 0
    assert w.workers[2].mode in (DroneMode.RETURNING, DroneMode.LANDING, DroneMode.LANDED)


def test_recovery_action_rules():
    assert algorithms.choose_recovery_action(DroneStatus.LOST, "x", None, config) == RecoveryAction.NONE
    assert algorithms.choose_recovery_action(DroneStatus.CRITICAL, "motor failure", GOOD, config) == RecoveryAction.LAND
    assert algorithms.choose_recovery_action(DroneStatus.CRITICAL, "critical battery", GOOD, config) == RecoveryAction.RETURN_TO_BASE
