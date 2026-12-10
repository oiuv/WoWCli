"""Native damage, healing and credited kills observed in a player session."""

from collections import deque
import struct
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


HEAL, PERIODIC, PARTY_KILL = 0x09FB, 0x0CF2, 0x048A
TYPES = {"damage", "heal", "kill"}


def decode_heal(reader):
    spell, absorbed, amount, overheal = (reader.read_u32() for _ in range(4))
    source, target = PacketGuid(), PacketGuid()
    target.masks(reader, (0,))
    source.masks(reader, (2, 6))
    target.masks(reader, (2,))
    critical = bool(reader.read_bit())
    source.masks(reader, (3, 0, 5))
    target.masks(reader, (3,))
    if reader.read_bit():
        raise ValueError("unexpected power data in heal")
    target.masks(reader, (7, 5))
    source.masks(reader, (7,))
    target.masks(reader, (4,))
    reader.read_bits(2)
    source.masks(reader, (4, 1))
    target.masks(reader, (1, 6))
    for guid, index in ((source, 2), (target, 6), (source, 5), (source, 3), (target, 7),
                        (source, 7), (source, 6), (source, 1), (target, 2), (target, 4),
                        (target, 3), (target, 0), (target, 5), (source, 0), (target, 1), (source, 4)):
        guid.seqs(reader, (index,))
    return source.value(), target.value(), {
        "type": "heal", "method": "spell", "spell_id": spell, "amount": amount,
        "effective_amount": max(0, amount - overheal), "overheal": overheal,
        "absorbed": absorbed, "critical": critical,
    }


def decode_periodic(reader):
    source, target = PacketGuid(), PacketGuid()
    target.masks(reader, (7,))
    source.masks(reader, (0, 7))
    target.masks(reader, (1,))
    if reader.read_bits(21) != 1:
        raise ValueError("expected a single periodic aura")
    target.masks(reader, (0,))
    has_overheal, has_absorb = not reader.read_bit(), not reader.read_bit()
    critical, has_overkill, has_school = bool(reader.read_bit()), not reader.read_bit(), not reader.read_bit()
    target.masks(reader, (5, 3))
    source.masks(reader, (1,))
    target.masks(reader, (2,))
    source.masks(reader, (6, 3, 4))
    if reader.read_bit():
        raise ValueError("unexpected power data in periodic aura")
    source.masks(reader, (2,))
    target.masks(reader, (6,))
    source.masks(reader, (5,))
    target.masks(reader, (4,))

    overheal = reader.read_u32() if has_overheal else 0
    amount, aura_type = reader.read_u32(), reader.read_u32()
    overkill = reader.read_u32() if has_overkill else 0
    absorbed = reader.read_u32() if has_absorb else 0
    school = reader.read_u32() if has_school else None
    source.seqs(reader, (5, 3))
    target.seqs(reader, (4,))
    spell = reader.read_u32()
    for guid, index in ((target, 6), (source, 7), (source, 1), (target, 5), (source, 0),
                        (target, 1), (target, 7), (source, 4), (target, 3), (source, 2),
                        (target, 0), (target, 2), (source, 6)):
        guid.seqs(reader, (index,))

    row = {"method": "periodic", "spell_id": spell, "amount": amount,
           "absorbed": absorbed, "critical": critical, "aura_type": aura_type}
    if aura_type in (3, 89):
        row.update(type="damage", overkill=overkill, effective_amount=max(0, amount - overkill), school_mask=school)
    elif aura_type in (8, 20):
        row.update(type="heal", overheal=overheal, effective_amount=max(0, amount - overheal))
    else:
        return None
    return source.value(), target.value(), row


def decode_kill(reader):
    source, target = PacketGuid(), PacketGuid()
    for guid, index in ((source, 7), (source, 2), (target, 1), (source, 4), (target, 2),
                        (target, 5), (source, 3), (source, 1), (source, 0), (target, 3),
                        (target, 0), (target, 4), (source, 6), (target, 7), (source, 5), (target, 6)):
        guid.masks(reader, (index,))
    for guid, index in ((source, 0), (source, 5), (target, 0), (target, 2), (source, 7),
                        (source, 6), (source, 1), (source, 4), (target, 4), (target, 1),
                        (source, 2), (target, 6), (target, 3), (target, 5), (target, 7), (source, 3)):
        guid.seqs(reader, (index,))
    return source.value(), target.value(), {"type": "kill"}


DECODERS = {HEAL: decode_heal, PERIODIC: decode_periodic, PARTY_KILL: decode_kill}


class CombatLog:
    def __init__(self):
        self.started = time.monotonic()
        self.events = deque(maxlen=512)
        self.spell_names = {}
        self.sequence = 0

    def receive(self, world, opcode, reader):
        result = DECODERS[opcode](reader)
        if reader.remaining():
            raise ValueError("unexpected combat log trailer")
        if result is not None:
            source, target, detail = result
            return self.record(world, source, target, detail)
        return None

    def damage(self, world, hit, method):
        spell = hit.get("spell")
        if method == "spell":
            school = hit["school"]
            overkill = hit["overkill"]
            critical = bool(hit["hit"] & 0x2)
        else:
            school = 0
            for mask, _, _ in hit["subs"]:
                school |= mask
            overkill = hit["over"]
            critical = bool(hit["hit"] & 0x200)
        amount = hit["dmg"]
        self.record(world, hit["attacker"], hit["victim"], {
            "type": "damage", "method": method, "spell_id": spell, "school_mask": school,
            "amount": amount, "effective_amount": max(0, amount - overkill), "overkill": overkill,
            "absorbed": hit["absorb"], "resisted": hit["resist"], "blocked": hit["blocked"],
            "critical": critical, "hit_flags": hit["hit"],
        })

    def record(self, world, source, target, detail):
        self.sequence += 1
        row = dict(detail, sequence=self.sequence, time_ms=int((time.monotonic() - self.started) * 1000),
                   source_guid=str(source) if source else None, target_guid=str(target) if target else None)
        for name, guid in (("source_entry", source), ("target_entry", target)):
            obj = world.play.objs.get(guid)
            row[name] = (obj.entry or None) if obj is not None else None
        spell = detail.get("spell_id")
        if spell:
            if spell not in self.spell_names:
                try:
                    item = world.client_catalog.lookup("spell", spell)
                except (OSError, ValueError, struct.error):
                    item = None
                self.spell_names[spell] = item["name"] if item else None
            row["spell_name"] = self.spell_names[spell]
        self.events.append(row)
        if world.char_guid and world.char_guid in (source, target):
            emit_data(world, "combat_event", row)
        return row

    def execute(self, world, args, options):
        if len(args) > 1 or options.keys() - {"limit", "type"}:
            raise ValueError("usage: combat-log [GUID|all] [limit=N] [type=damage|heal|kill]")
        limit = int(options.get("limit", 25))
        if not 1 <= limit <= 200:
            raise ValueError("combat-log limit must be between 1 and 200")
        kind = options.get("type")
        if kind and kind not in TYPES:
            raise ValueError("combat-log type must be damage, heal, or kill")
        scoped = not args or args[0].lower() != "all"
        guid = str(int(args[0], 0)) if scoped and args else str(world.char_guid) if scoped else None
        matches = [row for row in self.events
                   if (guid is None or guid in (row["source_guid"], row["target_guid"]))
                   and (not kind or kind == row["type"])]
        emit_data(world, "combat_log", {"guid": guid, "type": kind, "events": matches[-limit:]})
