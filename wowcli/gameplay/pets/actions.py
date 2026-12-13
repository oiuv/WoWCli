"""Inspect and configure the current combat pet using a fresh control bar."""

import struct

from wowcli.gameplay import aura_cancel, control_bar, spellbook
from wowcli.session import emit_data


COMMANDS = {"pet-spells", "pet-cooldowns", "pet-autocast", "pet-bar", "pet-auras", "pet-aura-cancel"}
SET_ACTION = 0x12E9
STOP_ATTACK = 0x065B
CANCEL_AURA = 0x12DA
SET_AUTOCAST = 0x06F0
REQUEST_PET_INFO = 0x135B
SPELL_CHANGES = {0x0282: "learned", 0x1CAE: "removed"}
PASSIVE, DISABLED, ENABLED = 0x01, 0x81, 0xC1
SPELL_TYPES = {PASSIVE, DISABLED, ENABLED}


def spell_change(world, opcode, reader):
    # These notifications carry no pet GUID. The control bar identifies the pet.
    count = reader.read_bits(22)
    if reader.remaining() != count * 4:
        raise ValueError("invalid combat pet spell count")
    ids = [reader.read_u32() for _ in range(count)]
    emit_data(world, "pet_spell_change", {"kind": SPELL_CHANGES[opcode], "spell_ids": ids})


def pet_auras(world, pack, verb, args):
    query = " ".join(args).strip().strip('"').strip()
    if verb == "pet-auras" and args:
        raise ValueError("usage: pet-auras")
    if verb == "pet-aura-cancel" and not query:
        raise ValueError("usage: pet-aura-cancel SPELL_ID_OR_NAME")
    play = world.play
    guid = play.controlled_guid()
    if not guid or play.vehicle:
        return {"status": "not_controlled" if play.vehicle else "no_pet", "request_sent": False}

    def present():
        pet = play.objs.get(guid)
        return not play.vehicle and play.controlled_guid() == guid and pet is not None and pet.alive()

    if not present():
        return {"status": "not_active", "pet_guid": str(guid), "request_sent": False}
    if verb == "pet-auras":
        snapshot = play.combat.snapshot(guid)
        for row in snapshot["auras"]:
            spell = spellbook.describe_spell(world, row["spell_id"], [])
            row.update(name=spell["name"], passive=spell["passive"],
                       beneficial=bool(row["flags"] & aura_cancel.POSITIVE))
        return {"status": "ok", "pet_guid": str(guid), "auras": snapshot["auras"],
                "aura_baseline_received": snapshot["aura_baseline_received"]}

    def send(spell):
        packed = pack(guid, (0, 3, 1, 4, 6, 2, 7, 5), (0, 5, 3, 4, 7, 2, 6, 1))
        world.send_packet(CANCEL_AURA, struct.pack("<I", spell) + packed)

    return dict(aura_cancel.cancel(world, guid, query, send, present), pet_guid=str(guid))


def stop_attack(world, pack, target_field, args):
    if args:
        raise ValueError("usage: pet-stop")
    play = world.play
    guid = play.controlled_guid()
    if not guid or play.vehicle:
        return {"status": "not_controlled" if play.vehicle else "no_pet"}
    pet = play.objs.get(guid)
    if pet is None or not pet.alive():
        return {"status": "not_active", "pet_guid": str(guid)}
    target = pet.u64(target_field)
    if not target:
        return {"status": "idle", "pet_guid": str(guid), "target_guid": None}

    def observed():
        return world.pet_attack_stop is not None and world.pet_attack_stop[:2] == (guid, target)

    world.pet_attack_stop = None
    world.send_packet(STOP_ATTACK, pack(guid, (7, 5, 1, 6, 0, 2, 4, 3), (2, 5, 0, 4, 1, 7, 6, 3)))
    stopped = play._wait(observed, 3.0)
    return {"status": "stopped" if stopped else "unconfirmed", "pet_guid": str(guid),
            "target_guid": str(target), "target_dead": world.pet_attack_stop[2] if stopped else None}


REACTIONS = {0: "passive", 1: "defensive", 2: "aggressive", 3: "assist"}
ORDERS = {0: "stay", 1: "follow", 2: "attack", 3: "abandon", 4: "move_to"}


def control_state(bar):
    if bar is None or bar.reaction is None or bar.command is None:
        return None
    return {"reaction": REACTIONS.get(bar.reaction, "unknown"), "reaction_id": bar.reaction,
            "command": ORDERS.get(bar.command, "unknown"), "command_id": bar.command}


def refresh(world, fields, *, timeout=4.):
    play = world.play
    pet = world.hunter_pets.active(world, fields)
    if pet["status"] != "active":
        return ("no_pet" if pet["status"] == "none" else "unconfirmed"), pet, None
    guid = int(pet["guid"])
    if play.vehicle or play.controlled_guid() != guid:
        return "not_controlled", pet, None
    before = play.control_bar
    world.send_packet(REQUEST_PET_INFO, b"")

    def updated():
        bar = play.control_bar
        return bar is not None and bar is not before and bar.owner == guid

    received = play._wait(updated, timeout)
    pet = world.hunter_pets.active(world, fields)
    if (not received or pet.get("guid") != str(guid) or pet["status"] != "active"
            or play.vehicle or play.controlled_guid() != guid):
        return "unconfirmed", pet, None
    return "ok", pet, play.control_bar


def describe(world, bar, query):
    slots = {}
    for slot, (action, kind) in enumerate(bar.buttons, 1):
        if action and kind in SPELL_TYPES:
            slots.setdefault(action, []).append(slot)
    by_id = int(query) if query.isdecimal() else None
    rows = []
    for spell, kind in sorted(bar.spells):
        if not spell or (by_id is not None and spell != by_id):
            continue
        row = spellbook.describe_spell(world, spell, slots.get(spell, []))
        if by_id is None and query.casefold() not in (row["name"] or "").casefold():
            continue
        row["autocast"] = {ENABLED: True, DISABLED: False}.get(kind)
        rows.append(row)
    return rows


def spell_changes(world, before, after):
    old = {spell for spell, _ in before.spells}
    new = {spell for spell, _ in after.spells}
    return {"learned": [row for row in describe(world, after, "") if row["spell_id"] not in old],
            "removed": [row for row in describe(world, before, "") if row["spell_id"] not in new]}


def _autocast_matches(bar, spell, wanted):
    return (dict(bar.spells).get(spell) == wanted and
            all(kind == wanted for action, kind in bar.buttons if action == spell and kind in SPELL_TYPES))


def autocast(world, fields, pack, args):
    if (len(args) != 2 or args[1] not in ("on", "off") or not args[0].isdecimal()
            or not 0 < int(args[0]) <= 0xFFFFFF):
        raise ValueError("usage: pet-autocast SPELL_ID on|off")
    spell, enable = int(args[0]), args[1] == "on"
    status, pet, bar = refresh(world, fields)
    result = {"spell_id": spell, "requested": enable, "pet_id": pet.get("pet_id"), "pet_guid": pet.get("guid")}
    if status != "ok":
        return dict(result, status=status)
    current = dict(bar.spells).get(spell)
    if current not in (ENABLED, DISABLED):
        return dict(result, status="unknown_spell" if current is None else "not_toggleable")
    result["previous"] = current == ENABLED
    wanted = ENABLED if enable else DISABLED
    if _autocast_matches(bar, spell, wanted):
        return dict(result, status="unchanged", autocast=enable)

    packed = pack(bar.owner, (0, 4, 2, 6, 1, 5, 3, 7), (5, 0, 4, 1, 7, 2, 3, 6))
    # The state bit immediately follows all eight GUID mask bits.
    packet = struct.pack("<I", spell) + packed[:1] + bytes([0x80 if enable else 0]) + packed[1:]
    world.send_packet(SET_AUTOCAST, packet)
    _, _, after = refresh(world, fields)
    if not after or after.owner != bar.owner:
        return dict(result, status="unconfirmed", autocast=None)
    value = {ENABLED: True, DISABLED: False}.get(dict(after.spells).get(spell))
    status = "changed" if _autocast_matches(after, spell, wanted) else "unconfirmed"
    return dict(result, status=status, autocast=value)


def _slots(world, bar):
    rows = []
    for index in range(3, 7):
        spell, kind = bar.buttons[index]
        name = spellbook.describe_spell(world, spell, [index + 1])["name"] if spell else None
        rows.append({"slot": index + 1, "spell_id": spell or None, "name": name,
                     "autocast": {ENABLED: True, DISABLED: False}.get(kind) if spell else None})
    return rows


def action_bar(world, fields, pack, args):
    if args and (len(args) != 2 or args[0] not in ("4", "5", "6", "7")
                 or (args[1] != "clear" and (not args[1].isdecimal() or not 0 < int(args[1]) <= 0xFFFFFF))):
        raise ValueError("usage: pet-bar [SLOT SPELL_ID|clear] (spell slots 4 to 7)")
    status, pet, bar = refresh(world, fields)
    result = {"pet_id": pet.get("pet_id"), "pet_guid": pet.get("guid")}
    if status != "ok":
        return dict(result, status=status)
    result["slots"] = _slots(world, bar)
    if not args:
        return dict(result, status="ok")
    slot = int(args[0])
    spell = 0 if args[1] == "clear" else int(args[1])
    previous, old_kind = bar.buttons[slot - 1]
    result.update(slot=slot, previous_spell_id=previous or None, requested_spell_id=spell or None)
    if old_kind not in SPELL_TYPES:
        return dict(result, status="reserved_slot")
    if previous == spell:
        return dict(result, status="unchanged")
    kind = PASSIVE
    if spell:
        kind = dict(bar.spells).get(spell)
        if kind not in SPELL_TYPES:
            return dict(result, status="unknown_spell")
        if kind == PASSIVE:
            # Manual-only spells and passives share the same wire type.
            passive = spellbook.describe_spell(world, spell, [])["passive"]
            if passive is not False:
                return dict(result, status="passive_spell" if passive else "passive_unknown")
        for row in result["slots"]:
            if row["spell_id"] == spell:
                return dict(result, status="already_assigned", assigned_slot=row["slot"])

    guid = pack(bar.owner, (1, 0, 5, 3, 2, 7, 6, 4), (5, 6, 7, 3, 2, 1, 4, 0))
    world.send_packet(SET_ACTION, struct.pack("<II", slot - 1, spell | (kind << 24)) + guid)
    _, _, after = refresh(world, fields)
    if not after or after.owner != bar.owner:
        return dict(result, status="unconfirmed", slots=None)
    status = "unconfirmed"
    if after.buttons[slot - 1] == (spell, kind):
        status = "assigned" if spell else "cleared"
    return dict(result, status=status, slots=_slots(world, after))


def execute(world, fields, pack, verb, args):
    if verb in ("pet-auras", "pet-aura-cancel"):
        event = "pet_auras" if verb == "pet-auras" else "pet_aura_cancel_result"
        emit_data(world, event, pet_auras(world, pack, verb, args))
        return
    if verb == "pet-cooldowns":
        spell = control_bar.cooldown_filter(verb, args)
        status, pet, bar = refresh(world, fields)
        rows = control_bar.active_cooldowns(bar, spell) if bar else None
        for row in rows or ():
            row["name"] = spellbook.describe_spell(world, row["spell_id"], [])["name"]
        emit_data(world, "pet_cooldowns", {"status": status, "pet_guid": pet.get("guid"),
                                           "spell_id": spell, "cooldowns": rows})
        return
    if verb == "pet-bar":
        emit_data(world, "pet_bar", action_bar(world, fields, pack, args))
        return
    if verb == "pet-autocast":
        emit_data(world, "pet_autocast", autocast(world, fields, pack, args))
        return
    status, pet, bar = refresh(world, fields)
    query = " ".join(args)
    spells = describe(world, bar, query) if bar else []
    emit_data(world, "pet_spells", {"status": status, "pet": pet, "spells": spells, "query": query})
