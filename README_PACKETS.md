# How Packets Are Sent To and Fro Between Drones and the Doctor

There are **no real network sockets**—packets travel in memory as Python dictionaries through **`Network`** (`core/network.py`), where every node (`"DOCTOR"`, `"D1"`–`"D9"`) has an inbox list (`self.inboxes[name]`).

---

## 1. Setup Before Flight (`core/world.py`, `core/security.py`)

1. Each drone runs an authenticated ECDH + ECDSA handshake with `DOCTOR` (`establish_session()`), deriving **two** separate 256-bit AES-GCM keys via HKDF-SHA256:
   * `uplink_key` (`D# -> DOCTOR`)
   * `downlink_key` (`DOCTOR -> D#`)
2. Every packet sealed by `SecureLink.seal(msg)` has this structure:

```python
{
    "src": "D1",            # or "DOCTOR"
    "dst": "DOCTOR",        # or "D1"
    "counter": 42,          # strictly increasing per link
    "nonce": b"...",        # fresh 12-byte random nonce
    "ciphertext": b"...",   # AES-256-GCM encrypted JSON (with AAD "src->dst#counter")
}
```

---

## 2. What `Network.send(packet)` Does on Every Trip (`core/network.py`)

1. **Reachability check:** Drops the packet (`dropped_link`) if either sender or receiver has `radio_ok == False` or `powered == False`.
2. **Random radio loss:** Drops the packet with a `3%` chance (`PACKET_LOSS_PROBABILITY = 0.03`, `dropped_random`).
3. **Eavesdrop / Tamper hook:** Saves a copy in `network.captured[src]` (for replay simulation) and, if `src` is flagged in `tamper_next`, flips one byte in `ciphertext`.
4. **Delivery:** Appends the packet to `self.inboxes[dst]`.

---

## 3. Uplink: Worker Drone → Doctor (Every `0.5 s`)

1. In `SwarmWorld.step()` (`core/world.py`), when `drone.telemetry_due(now)` fires (`TELEMETRY_INTERVAL = 0.5` s, staggered per drone), `drone.make_report(now)` builds a JSON dictionary containing `battery`, `motor`, `gps_ok`, `sensor_ok`, `processing_ok`, `position`, and `mode`.
2. `drone.link.seal(report)` encrypts it with `uplink_key` and passes it to `network.send(...)`, placing it in `inboxes["DOCTOR"]`.
3. Later in that same `step()`, `network.receive_all("DOCTOR")` pops all packets from `DOCTOR`'s inbox and feeds them to `doctor.receive(packet, now)`, which verifies the AES-GCM tag and monotonic counter via `doctor.links[drone_id].open(packet)` and updates `HealthRecord`.

---

## 4. Downlink: Doctor → Worker Drone (Every `0.5 s` + Recovery Orders)

1. In `doctor.evaluate(now)` (`core/doctor.py`):
   * If a drone fails (`CRITICAL` or `LOST`), `_state_machine()` immediately seals a `"LAND"` or `"RETURN_TO_BASE"` packet (unless `RecoveryAction.NONE`).
   * Every `COMMAND_INTERVAL = 0.5` s, `_formation_commands()` seals a `"FORMATION"` packet (`offset`, `center`, `center_velocity`) for each active drone using `downlink_key`.
2. `SwarmWorld.step()` sends those packets through `network.send(...)` into `inboxes["D1"]`, `inboxes["D2"]`, etc.
3. On the next tick, `network.receive_all(drone.name)` pops each drone's inbox and passes the packets to `drone.handle_packet(packet, now)` to decrypt and apply the command.
