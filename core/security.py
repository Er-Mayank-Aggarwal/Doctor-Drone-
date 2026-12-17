"""
security.py - secure telemetry between the drones and the Doctor.

Design (what the project report should describe):

 1. Before flight every drone gets a long-term ECDSA identity key (P-256).
    The Doctor keeps a registry of the drones' PUBLIC keys, and every drone
    knows the Doctor's public key.  (Like provisioning keys at the hangar.)

 2. Authenticated key establishment (once per flight, per drone):
        drone  -> doctor : drone_id, ephemeral ECDH public key, ECDSA signature
        doctor -> drone  : ephemeral ECDH public key, ECDSA signature
    Both verify signatures, run ECDH, and feed the shared secret into HKDF to
    get TWO 256-bit AES keys: one for uplink (drone->doctor), one for downlink.

 3. Every message afterwards uses AES-GCM:
        - confidentiality (nobody can read telemetry)
        - integrity + authenticity (any changed byte -> InvalidTag)
        - the header (src, dst, counter) is "associated data": authenticated
          but not encrypted.
        - a strictly increasing counter blocks replayed packets.

    RSA / ECDSA is used ONLY for the handshake. Encrypting every telemetry
    message with RSA would be slow and is not how real systems work.
"""
import json
import os

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class SecurityError(Exception):
    """Raised when a packet must be rejected. `kind` says why."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind   # "AUTH_FAIL" | "REPLAY" | "UNKNOWN_SENDER" | "BAD_SIGNATURE"


def _public_bytes(public_key) -> bytes:
    return public_key.public_bytes(serialization.Encoding.X962,
                                   serialization.PublicFormat.UncompressedPoint)


class Identity:
    """Long-term signing key of one node (a drone or the Doctor)."""

    def __init__(self, name: str):
        self.name = name
        self._private_key = ec.generate_private_key(ec.SECP256R1())
        self.public_key = self._private_key.public_key()

    def sign(self, data: bytes) -> bytes:
        return self._private_key.sign(data, ec.ECDSA(hashes.SHA256()))

    @staticmethod
    def verify(public_key, signature: bytes, data: bytes) -> None:
        try:
            public_key.verify(signature, data, ec.ECDSA(hashes.SHA256()))
        except InvalidSignature:
            raise SecurityError("BAD_SIGNATURE", "handshake signature is invalid")


class SecureLink:
    """One end of an encrypted channel. Each side owns its own SecureLink object."""

    def __init__(self, local_name: str, peer_name: str, tx_key: bytes, rx_key: bytes):
        self.local_name = local_name
        self.peer_name = peer_name
        self._tx = AESGCM(tx_key)
        self._rx = AESGCM(rx_key)
        self.tx_counter = 0          # last counter we sent
        self.rx_last_counter = 0     # highest counter we accepted

    @staticmethod
    def _aad(src: str, dst: str, counter: int) -> bytes:
        return f"{src}->{dst}#{counter}".encode()

    def seal(self, message: dict) -> dict:
        """Encrypt a message and return a packet ready for the network."""
        self.tx_counter += 1
        nonce = os.urandom(12)                       # 96-bit random nonce, never reused
        plaintext = json.dumps(message).encode()
        aad = self._aad(self.local_name, self.peer_name, self.tx_counter)
        return {
            "src": self.local_name,
            "dst": self.peer_name,
            "counter": self.tx_counter,
            "nonce": nonce,
            "ciphertext": self._tx.encrypt(nonce, plaintext, aad),
        }

    def open(self, packet: dict) -> dict:
        """Verify + decrypt a packet. Raises SecurityError if anything is wrong."""
        aad = self._aad(packet["src"], packet["dst"], packet["counter"])
        try:
            plaintext = self._rx.decrypt(packet["nonce"], packet["ciphertext"], aad)
        except InvalidTag:
            raise SecurityError("AUTH_FAIL", "packet was modified or forged")
        # Check the counter only AFTER authentication, so an attacker cannot
        # push our counter forward with fake packets.
        if packet["counter"] <= self.rx_last_counter:
            raise SecurityError("REPLAY", f"old counter {packet['counter']} replayed")
        self.rx_last_counter = packet["counter"]
        return json.loads(plaintext)


def _derive_keys(shared_secret: bytes, transcript: bytes):
    material = HKDF(algorithm=hashes.SHA256(), length=64, salt=None,
                    info=b"doctor-drone-session|" + transcript).derive(shared_secret)
    return material[:32], material[32:]          # (uplink_key, downlink_key)


def establish_session(drone_identity: Identity, doctor_identity: Identity,
                      doctor_registry: dict, doctor_public_key_known_by_drone):
    """Simulate the 2-message authenticated ECDH handshake.

    Returns (drone_side_link, doctor_side_link).
    Raises SecurityError if any signature or identity check fails.
    """
    # --- message 1: drone -> doctor ------------------------------------
    drone_eph = ec.generate_private_key(ec.SECP256R1())
    drone_eph_pub = _public_bytes(drone_eph.public_key())
    hello = {
        "id": drone_identity.name,
        "eph": drone_eph_pub,
        "sig": drone_identity.sign(b"HELLO|" + drone_identity.name.encode() + drone_eph_pub),
    }

    # --- doctor checks message 1 ----------------------------------------
    registered_key = doctor_registry.get(hello["id"])
    if registered_key is None:
        raise SecurityError("UNKNOWN_SENDER", f"{hello['id']} is not a registered drone")
    Identity.verify(registered_key, hello["sig"], b"HELLO|" + hello["id"].encode() + hello["eph"])

    # --- message 2: doctor -> drone -------------------------------------
    doctor_eph = ec.generate_private_key(ec.SECP256R1())
    doctor_eph_pub = _public_bytes(doctor_eph.public_key())
    transcript = hello["id"].encode() + hello["eph"] + doctor_eph_pub
    reply = {"eph": doctor_eph_pub, "sig": doctor_identity.sign(b"REPLY|" + transcript)}

    # --- drone checks message 2 -----------------------------------------
    Identity.verify(doctor_public_key_known_by_drone, reply["sig"], b"REPLY|" + transcript)

    # --- both sides compute the same keys independently ------------------
    def load(pub_bytes):
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub_bytes)

    drone_secret = drone_eph.exchange(ec.ECDH(), load(reply["eph"]))
    doctor_secret = doctor_eph.exchange(ec.ECDH(), load(hello["eph"]))
    up_d, down_d = _derive_keys(drone_secret, transcript)
    up_x, down_x = _derive_keys(doctor_secret, transcript)

    drone_link = SecureLink(drone_identity.name, doctor_identity.name, tx_key=up_d, rx_key=down_d)
    doctor_link = SecureLink(doctor_identity.name, drone_identity.name, tx_key=down_x, rx_key=up_x)
    return drone_link, doctor_link
