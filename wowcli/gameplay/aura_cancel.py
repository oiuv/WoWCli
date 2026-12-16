"""Stop an observed beneficial aura on the character or controlled pet."""

import struct

from wowcli.session import emit_data


CANCEL_AURA = 0x1861
POSITIVE = 0x02
MASK_ORDER = (6, 5, 1, 0, 4, 3, 2, 7)
BYTE_ORDER = (3, 2, 1, 0, 4, 7, 5, 6)


def encode_request(writer, guid, spell):
    value = guid.to_bytes(8, "little")
    bits = writer()
    bits.bit(False)  # Reserved bit before the GUID mask.
    for index in MASK_ORDER:
        bits.bit(bool(value[index]))
    return (struct.pack("<I", spell) + bits.flush()
            + bytes(value[index] ^ 1 for index in BYTE_ORDER if value[index]))


def _current(world, guid):
    return {slot: aura for slot, (_, aura) in world.play.combat.auras.get(guid, {}).items()}


def _resolve_spell(world, query, current):
    if query.isdecimal():
        spell = int(query)
        if 1 <= spell <= 0xFFFFFFFF:
            return spell
        raise ValueError("spell ID is out of range")

    matches = []
    for spell in sorted({aura["spell_id"] for aura in current.values()}):
        try:
            record = world.client_catalog.lookup("spell", spell)
        except (OSError, ValueError, struct.error):
            raise ValueError("aura names require the extracted spell table. Use the spell ID.") from None
        if record and (record["name"] or "").casefold() == query.casefold():
            matches.append(spell)
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ValueError("more than one observed aura has that name. Use the spell ID.")
    raise ValueError("no observed aura has that name. List current auras with combat-state.")


def execute(world, writer, args):
    query = " ".join(args).strip()
    if len(query) > 1 and query[0] == query[-1] == '"':
        query = query[1:-1].strip()
    if not query:
        raise ValueError("usage: aura-cancel SPELL_ID_OR_NAME")
    if world.play.me() is None:
        raise ValueError("player state has not arrived yet")

    def send(spell):
        world.send_packet(CANCEL_AURA, encode_request(writer, world.char_guid, spell))

    result = cancel(world, world.char_guid, query, send, lambda: world.play.me() is not None)
    emit_data(world, "aura_cancel_result", result)


def cancel(world, guid, query, send, present, *, timeout=3.0):
    current = _current(world, guid)
    spell = _resolve_spell(world, query, current)

    def slots():
        return sorted(slot for slot, aura in _current(world, guid).items() if aura["spell_id"] == spell)

    before = sorted(slot for slot, aura in current.items() if aura["spell_id"] == spell)
    after = before
    sent = False
    if not before:
        status = "not_active" if guid in world.play.combat.complete_auras else "not_observed"
    elif not all(current[slot]["flags"] & POSITIVE for slot in before):
        status = "not_beneficial"
    else:
        try:
            passive = world.client_catalog.spell_passive(spell)
        except (OSError, ValueError, struct.error):
            passive = None
        if passive:
            status = "passive"
        else:
            send(spell)
            sent = True
            world.play._wait(lambda: not present() or not slots(), timeout)
            after = slots()
            status = "removed" if present() and not after else "unconfirmed"
    return {"spell_id": spell, "status": status, "request_sent": sent,
            "slots_before": before, "slots_after": after}
