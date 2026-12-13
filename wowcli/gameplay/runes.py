"""Death knight rune observations and paired cooldown estimates for build 18414."""

from collections import deque
import math
import struct
import time

from wowcli.session import emit_data, recent_events


DEATH_KNIGHT = 6
CONVERT, RESYNC = 0x1A1B, 0x15E3
NAMES = ("blood", "unholy", "frost", "death")
BASE = (0, 0, 1, 1, 2, 2)


def _rates(player, start):
    rates = []
    for index in range(len(NAMES)):
        raw = player.u32(start + index) if player else 0
        rate, = struct.unpack("<f", struct.pack("<I", raw))
        rates.append(rate if math.isfinite(rate) and rate > 0 else None)
    return rates


def _delays(report, types, rates):
    """Player::ConsumeRune queues the second depleted slot behind its partner."""
    ready = report["after_mask"]
    progress = report["readiness"]
    delays = [0 if ready & (1 << i) else None for i in range(6)]
    for first in (0, 2, 4):
        spent = [i for i in (first, first + 1) if delays[i] is None]
        if len(spent) == 2:
            # A tie gives no ordering unless the cast spent one or both slots.
            before = report.get("before_mask") or 0
            if progress[first] == progress[first + 1]:
                new = [i for i in spent if before & (1 << i)]
                if not new:
                    continue
                if new == [first]:
                    spent.reverse()
            elif progress[first] < progress[first + 1]:
                spent.reverse()
        total = 0
        for i in spent:
            rate = rates[types[i]]
            if not rate or progress[i] == 255:
                break
            total += 1000 * (1 - progress[i] / 255) / rate
            delays[i] = round(total)
    return delays


def _choose(slots, counts):
    # Take matching base types in slot order, then use death runes for any shortage.
    remaining = dict(zip(NAMES, counts))
    chosen = []
    wild = []
    for row in slots:
        kind = row["type"]
        if kind == "death":
            wild.append(row["slot"])
        elif remaining[kind]:
            chosen.append(row["slot"])
            remaining[kind] -= 1
    needed = sum(remaining.values())
    return chosen + wild[:needed] if needed <= len(wild) else None


def allocation(slots, counts):
    """Return sufficiency and one-based slots, leaving uncertain availability unknown."""
    ready = [row for row in slots if row["estimated_remaining_ms"] == 0]
    possible = [row for row in slots if row["estimated_remaining_ms"] in (0, None)]
    chosen = _choose(ready, counts)
    best = _choose(possible, counts)
    if chosen is not None:
        return True, chosen if chosen == best else None
    return (False if best is None else None), None


class Runes:
    def __init__(self, regen_field):
        self.regen_field = regen_field
        self.types = list(BASE)
        self.latest = None
        self.observed_at = None
        self.delays = [None] * 6
        self.history = deque(maxlen=50)

    def _record(self, world, event):
        if "readiness" in event:
            rates = _rates(world.play.me(), self.regen_field)
            self.delays = _delays(event, self.types, rates)
            self.latest = event
            self.observed_at = time.monotonic()
        self.history.append(event)
        emit_data(world, "rune_update", event)

    def observe_cast(self, world, reply):
        if world.play.char_class != DEATH_KNIGHT or reply["caster_guid"] != str(world.char_guid):
            return
        data = reply["runes"]
        if (len(data["readiness"]) != 6 or data["after_mask"] is None or data["after_mask"] > 63
                or (data["before_mask"] or 0) > 63):
            return
        self._record(world, dict(data, source="cast", spell_id=reply["spell_id"],
                                 cast_sequence=reply["cast_sequence"]))

    def receive(self, world, opcode, reader):
        if world.play.char_class != DEATH_KNIGHT:
            return
        if opcode == CONVERT:
            kind, index = reader.read_u8(), reader.read_u8()
            if kind >= len(NAMES) or index >= len(BASE) or reader.remaining():
                raise ValueError("invalid rune conversion")
            self.types[index] = kind
            self._record(world, {"source": "conversion", "slot": index + 1, "type": NAMES[kind]})
            return

        if reader.read_bits(23) != 6:
            raise ValueError("expected six runes")
        pairs = [(reader.read_u8(), reader.read_u8()) for _ in BASE]
        if reader.remaining() or any(kind >= len(NAMES) for _, kind in pairs):
            raise ValueError("invalid rune resync")
        self.types = [kind for _, kind in pairs]
        progress = [amount for amount, _ in pairs]
        ready = sum(1 << i for i, amount in enumerate(progress) if amount == 255)
        self._record(world, {"source": "resync", "after_mask": ready, "readiness": progress,
                             "types": [NAMES[kind] for kind in self.types]})

    def snapshot(self, world):
        if world.play.char_class != DEATH_KNIGHT:
            return {"status": "not_applicable", "slots": []}
        data = self.latest
        age = None if data is None else max(0, int((time.monotonic() - self.observed_at) * 1000))
        slots = []
        for i, kind in enumerate(self.types):
            delay = self.delays[i]
            slots.append({
                "slot": i + 1, "base_type": NAMES[BASE[i]], "type": NAMES[kind],
                "reported_ready": bool(data["after_mask"] & (1 << i)) if data else None,
                "readiness": data["readiness"][i] if data else None,
                "estimated_remaining_ms": max(0, delay - age) if delay is not None else None,
            })
        return {"status": "observed" if data else "not_observed", "age_ms": age, "slots": slots,
                "last_report": data}

    def execute(self, world, args):
        recent = recent_events(self.history, "runes", args)
        emit_data(world, "runes", dict(self.snapshot(world), recent=recent))
