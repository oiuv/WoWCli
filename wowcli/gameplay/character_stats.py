"""Character sheet, played time and daily reset clock observed on build 18414."""

from datetime import datetime, timezone
import math
import struct

from wowcli.gameplay.calendar_packets import decode_time
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


PLAYED_TIME_REQUEST, PLAYED_TIME_REPLY = 0x03F6, 0x11E2
SERVER_TIME_REQUEST, SERVER_TIME_REPLY = 0x0640, 0x100F
INEBRIATION = 0x1E9E
STATES = ("sober", "tipsy", "drunk", "smashed")
LOGIN_CLOCK, TIMEZONES = 0x082B, 0x19C1
CLOCK_MESSAGES = {LOGIN_CLOCK: "SMSG_LOGIN_SETTIMESPEED", TIMEZONES: "SMSG_SET_TIMEZONE_INFORMATION"}


def observe_inebriation(world, reader):
    # Player::SetDrunkValue also broadcasts the transition to bystanders.
    guid = PacketGuid()
    guid.masks(reader, (0, 4, 2, 6, 5, 1, 3, 7))
    guid.seqs(reader, (3,))
    item_id, state = reader.read_u32(), reader.read_u32()
    guid.seqs(reader, (4, 6, 7, 0, 2, 5, 1))
    if reader.remaining() or state >= len(STATES) or not guid.value():
        raise ValueError("invalid inebriation change")
    if guid.value() != world.char_guid:
        return
    world.last_inebriation = {"state": STATES[state], "item_id": item_id or None}
    emit_data(world, "inebriation_changed", world.last_inebriation)


def inebriation(world, player_bytes, aura):
    percent = (player_bytes >> 8) & 0xff
    state = 3 if percent >= 90 else 2 if percent >= 50 else 1 if percent else 0
    return {"percent": percent, "state": STATES[state], "aura_modifier": _signed(aura),
            "last_change": getattr(world, "last_inebriation", None)}


def decode_clock(opcode, reader):
    if opcode == TIMEZONES:
        sizes = reader.read_bits(7), reader.read_bits(7)
        if sum(sizes) != reader.remaining():
            raise ValueError("invalid timezone label sizes")
        return {"timezone_labels": [reader.read_string(size).decode("utf-8") for size in sizes]}

    reader.read_u32()
    local = decode_time(reader.read_u32())
    reader.read_u32()
    secondary = decode_time(reader.read_u32())
    rate = reader.read_f32()
    if reader.remaining() or not math.isfinite(rate) or rate < 0:
        raise ValueError("invalid login clock")
    return {"local_time": local, "secondary_local_time": secondary, "minutes_per_second": rate}


def _utc(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


def decode_server_time(body):
    if len(body) != 8:
        raise ValueError("invalid server time reply size")
    now, remaining = struct.unpack("<II", body)
    # The realm subtracts time() from its deadline and serializes an unsigned
    # value. Do not report an overdue reset as a date many decades away.
    if remaining > 25 * 3600:
        remaining = None
    reset = now + remaining if remaining is not None else None
    return {"server_time_unix": now, "server_time_utc": _utc(now),
            "daily_reset_in_seconds": remaining, "daily_reset_unix": reset,
            "daily_reset_utc": _utc(reset) if reset is not None else None}


def server_time(world):
    if world.play.me() is None:
        raise ValueError("wait for the character")
    world.server_time_reply = None
    world.send_packet(SERVER_TIME_REQUEST, b"")
    if not world.play._wait(lambda: world.server_time_reply is not None, 5.0):
        raise ValueError("server time not confirmed")
    if getattr(world, "login_clock", None):
        return dict(world.server_time_reply, login_clock=world.login_clock.copy())
    return world.server_time_reply


def decode_played_time(body):
    if len(body) != 9:
        raise ValueError("invalid played time reply size")
    total, level, display = struct.unpack("<IIB", body)
    if display not in (0, 1):
        raise ValueError("invalid played time display flag")
    return total, level, display


def played_time(world, *, display=False):
    """Read both counters from the active realm, including for refund estimates."""
    if world.play.me() is None:
        raise ValueError("wait for the character")
    guid = world.char_guid
    world.played_time_reply = None
    world.send_packet(PLAYED_TIME_REQUEST, bytes((int(display),)))

    def matched():
        return world.played_time_reply is not None and world.played_time_reply[2] == int(display)

    if not world.play._wait(matched, 5.0) or world.char_guid != guid:
        raise ValueError("played time not confirmed for this character")
    total, current, _ = world.played_time_reply
    return {"character": world.char_name, "guid": str(guid), "level": world.play.player_level(),
            "total_seconds": total, "level_seconds": current}


ATTRIBUTES = ("strength", "agility", "stamina", "intellect", "spirit")
MAGIC_SCHOOLS = ("holy", "fire", "nature", "frost", "shadow", "arcane")
RATING_SLOTS = {
    "dodge": 2, "parry": 3, "block": 4,
    "melee_hit": 5, "ranged_hit": 6, "spell_hit": 7,
    "melee_crit": 8, "ranged_crit": 9, "spell_crit": 10,
    "resilience_crit_taken": 14, "resilience_damage_taken": 15,
    "melee_haste": 17, "ranged_haste": 18, "spell_haste": 19,
    "expertise": 23, "armor_penetration": 24, "mastery": 25, "pvp_power": 26,
}


def _signed(word):
    return word - (1 << 32) if word & 0x80000000 else word


def _float(word):
    value = struct.unpack("<f", struct.pack("<I", word))[0]
    return value if math.isfinite(value) else None


def main_hand_minimum(player, object_end):
    return _float(player.u32(object_end + 0x040))


def _attack_power(word, multiplier):
    base = _signed(word)
    if base < 0:
        return 0.0
    return base * (1.0 + multiplier) if multiplier is not None else None


def snapshot(world, object_end, unit_end, level_field):
    player = world.play.me()
    if player is None or not player.u32(level_field):
        raise ValueError("player state has not arrived yet")

    def unit(offset):
        return player.u32(object_end + offset)

    def personal(offset):
        return player.u32(unit_end + offset)

    attributes = {name: unit(0x052 + i) for i, name in enumerate(ATTRIBUTES)}
    modifiers = {
        "positive": {name: _signed(unit(0x057 + i)) for i, name in enumerate(ATTRIBUTES)},
        "negative": {name: _signed(unit(0x05C + i)) for i, name in enumerate(ATTRIBUTES)},
    }
    defense = {
        "armor": unit(0x061),
        "resistances": {name: unit(0x062 + i) for i, name in enumerate(MAGIC_SCHOOLS)},
        "block_pct": _float(personal(0x5A9)),
        "dodge_pct": _float(personal(0x5AA)),
        "parry_pct": _float(personal(0x5AB)),
    }
    weapons = {
        "main_hand": {"swing_time_ms": unit(0x038), "min_damage": main_hand_minimum(player, object_end),
                      "max_damage": _float(unit(0x041)), "crit_pct": _float(personal(0x5AC))},
        "off_hand": {"swing_time_ms": unit(0x039), "min_damage": _float(unit(0x042)),
                     "max_damage": _float(unit(0x043)), "crit_pct": _float(personal(0x5AE))},
        "ranged": {"swing_time_ms": unit(0x03A), "min_damage": _float(unit(0x081)),
                   "max_damage": _float(unit(0x082)), "crit_pct": _float(personal(0x5AD))},
    }
    # Attack times and attribute buff fields are converted to integer words by
    # the realm before transmission. Weapon damage and percentages remain floats.
    attack_power = {
        "melee": _attack_power(unit(0x079), _float(unit(0x07C))),
        "ranged": _attack_power(unit(0x07D), _float(unit(0x080))),
    }
    spells = {
        "cast_time_multiplier": _float(unit(0x049)),
        "healing_bonus": _signed(personal(0x699)),
        "damage_bonus": {name: _signed(personal(0x685 + i)) for i, name in enumerate(MAGIC_SCHOOLS)},
        "crit_pct": {name: _float(personal(0x5B0 + i)) for i, name in enumerate(MAGIC_SCHOOLS)},
    }
    ratings = {name: personal(0x6C4 + index) for name, index in RATING_SLOTS.items()}
    return {
        "character": world.char_name, "guid": str(world.char_guid),
        "race_id": world.char_race, "class_id": world.char_class, "level": player.u32(level_field),
        "inebriation": inebriation(world, personal(0x008), personal(0x320)),
        "attributes": attributes, "attribute_modifiers": modifiers, "defense": defense,
        "attack_power": attack_power, "weapons": weapons, "spells": spells,
        "combat_ratings": ratings, "mastery": _float(personal(0x5B8)),
    }
