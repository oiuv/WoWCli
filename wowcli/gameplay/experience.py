"""Character experience and distinct reward notifications on build 18414."""

from collections import deque

from wowcli.gameplay.character_stats import ATTRIBUTES
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


XP_GAIN, EXPLORATION, LEVEL_UP = 0x1E9A, 0x189A, 0x1961
RESTING, NO_XP_GAIN = 0x20, 0x02000000
HISTORY_LIMIT = 50


def decode_gain(reader):
    victim = PacketGuid()
    without_victim = reader.read_bit()
    victim.masks(reader, (1, 2, 7, 4, 3))
    reader.read_bit()
    victim.masks(reader, (0, 5, 6))
    reader.read_bit()
    victim.seqs(reader, (4, 2))
    recruit_bonus = reader.read_u8()
    reader.read_f32()  # This realm always writes 1.0 for the group multiplier.
    victim.seqs(reader, (7, 1, 3, 6))
    amount = reader.read_u32()
    base = None if without_victim else reader.read_u32()
    victim.seqs(reader, (0, 5))
    guid = victim.value()
    if (recruit_bonus > 1 or bool(guid) == bool(without_victim)
            or (base is not None and base > amount)):
        raise ValueError("inconsistent experience gain")
    return {"amount": amount, "victim_guid": str(guid) if guid else None,
            "base": base, "bonus": amount - base if base is not None else None,
            "recruit_bonus": bool(recruit_bonus)}


def decode_exploration(reader):
    return {"area_id": reader.read_u32(), "reported_xp": reader.read_u32()}


def decode_level(reader):
    health = reader.read_i32()
    stats = {name: reader.read_i32() for name in ATTRIBUTES}
    reader.read_u32()  # ByteBuffer promotes the reserved C++ bool to int32.
    level = reader.read_u32()
    mana = reader.read_i32()
    reader.skip(16)  # Four reserved power slots.
    return {"level": level, "health_delta": health, "mana_delta": mana, "stat_deltas": stats}


DECODERS = {XP_GAIN: ("xp_gain", decode_gain), EXPLORATION: ("area_discovered", decode_exploration),
            LEVEL_UP: ("level_up", decode_level)}


class ExperienceLog:
    def __init__(self):
        self.total = 0
        self.history = deque(maxlen=HISTORY_LIMIT)

    def receive(self, world, opcode, reader):
        event, decode = DECODERS[opcode]
        row = decode(reader)
        if reader.remaining():
            raise ValueError("unexpected experience packet size")
        # Exploration can report the same reward immediately after SMSG_LOG_XPGAIN.
        if opcode == XP_GAIN:
            self.total += row["amount"]
        self.history.append(dict(event=event, **row))
        emit_data(world, event, row)

    def query(self, world, fields, args):
        limit = 10
        if args:
            size = args[0].removeprefix("limit=")
            if len(args) != 1 or size == args[0] or not size.isdecimal() or int(size) > HISTORY_LIMIT:
                raise ValueError(f"usage: experience [limit=0..{HISTORY_LIMIT}]")
            limit = int(size)
        me = world.play.me()
        if me is None:
            raise ValueError("wait for the character")
        level = world.play.player_level()
        flags, current, target, rested, maximum = (me.u32(field) for field in fields)
        capped = level >= maximum if maximum else None
        return {"level": level, "max_level": maximum or None, "at_max_level": capped,
                "current": current, "next_level_at": target,
                "remaining": max(0, target - current) if target and not capped else None,
                "rested_xp": rested, "resting": bool(flags & RESTING),
                "xp_disabled": bool(flags & NO_XP_GAIN), "session_xp": self.total,
                "recent": list(self.history)[-limit:] if limit else []}
