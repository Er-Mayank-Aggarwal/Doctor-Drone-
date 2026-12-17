"""
network.py - a very simple simulated radio network.

Packets are delivered instantly into the receiver's inbox unless:
  - the sender's or receiver's radio is down (comm_loss fault, power loss), or
  - random packet loss hits (config.PACKET_LOSS_PROBABILITY).

It also lets the "attacker" eavesdrop (capture packets), modify the next
packet in flight (tamper) and inject its own packets (replay / spoof).
"""
import copy
from collections import defaultdict


class Network:
    def __init__(self, rng, loss_probability: float, is_reachable):
        self.rng = rng
        self.loss_probability = loss_probability
        self.is_reachable = is_reachable        # function(name) -> bool
        self.inboxes = defaultdict(list)
        self.captured = {}                      # src name -> last packet seen on air
        self.tamper_next = set()                # src names whose next packet gets corrupted
        self.stats = {"sent": 0, "delivered": 0, "dropped_link": 0, "dropped_random": 0,
                      "injected": 0}

    def send(self, packet: dict) -> bool:
        self.stats["sent"] += 1
        src, dst = packet["src"], packet["dst"]
        if not (self.is_reachable(src) and self.is_reachable(dst)):
            self.stats["dropped_link"] += 1
            return False
        if self.rng.random() < self.loss_probability:
            self.stats["dropped_random"] += 1
            return False

        self.captured[src] = copy.deepcopy(packet)        # attacker can record anything on air
        if src in self.tamper_next:                        # man-in-the-middle flips one byte
            self.tamper_next.discard(src)
            packet = copy.deepcopy(packet)
            ct = bytearray(packet["ciphertext"])
            ct[len(ct) // 2] ^= 0xFF
            packet["ciphertext"] = bytes(ct)

        self.inboxes[dst].append(packet)
        self.stats["delivered"] += 1
        return True

    def inject(self, packet: dict) -> None:
        """Attacker transmits directly (ignores the victim's radio state)."""
        self.stats["injected"] += 1
        self.inboxes[packet["dst"]].append(packet)

    def receive_all(self, name: str) -> list:
        packets = self.inboxes.pop(name, [])
        return packets
