"""Issue a counted combat pet cast and observe the matching reply."""

import math

from wowcli.gameplay import controlled_cast, spellbook, targeting
from wowcli.gameplay.casting import ground_destination
from wowcli.gameplay.control_bar import SLOT_COUNT
from wowcli.gameplay.pets.actions import SPELL_TYPES
from wowcli.packet import BitWriter, guid_byte_seq


USAGE = "usage: pet-cast-confirm SLOT|SPELL [NAME_OR_GUID|target=ENTRY|at=X,Y,Z] [timeout=SECONDS]"


def _parse(world, args):
    timeout = 8.
    if args and args[-1].startswith("timeout="):
        timeout = float(args[-1][8:])
        args = args[:-1]
    if not 1 <= len(args) <= 2 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)
    if not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFF:
        raise ValueError(USAGE)
    target = destination = None
    if len(args) == 2:
        arg = args[1]
        if arg.startswith("at="):
            destination = ground_destination(arg[3:])
        elif arg.startswith("target="):
            entry = int(arg[7:])
            if not 0 < entry <= 0xFFFFFFFF:
                raise ValueError(USAGE)
            unit = world.play.nearest(entry, ("unit",), lambda obj: obj.alive())
            if not unit:
                raise ValueError("no living creature of that entry is visible")
            target = unit.guid
        else:
            target = targeting.visible_unit(world, arg).guid
    return int(args[0]), target, destination, timeout


def execute(world, args, summon_field):
    token, target, destination, timeout = _parse(world, args)
    play = world.play
    player = play.me()
    pet = player.u64(summon_field) if player else 0
    slot = token if token <= SLOT_COUNT else None
    info = {"pet_guid": str(pet) if pet else None, "slot": slot, "spell_id": None if slot else token,
            "requested_target_guid": str(target) if target else None, "destination": destination,
            "request_sent": False}
    if not pet:
        return dict(info, status="no_pet")
    if play.vehicle or play.controlled_guid() != pet:
        return dict(info, status="not_controlled")
    if pet not in play.objs or not play.objs[pet].alive():
        return dict(info, status="not_active")
    bar = play.control_bar
    if bar is None or bar.owner != pet:
        return dict(info, status="no_pet_bar")
    spell = token
    if slot:
        spell, kind = bar.buttons[slot - 1]
        if kind not in SPELL_TYPES or not spell:
            return dict(info, status="not_spell_slot")
        info["spell_id"] = spell
    if spell not in dict(bar.spells) and not any(s == spell and k in SPELL_TYPES for s, k in bar.buttons):
        return dict(info, status="not_known")
    if spellbook.describe_spell(world, spell, [])["passive"]:
        return dict(info, status="passive")

    # CMSG_PET_ACTION has no sequence. The counted request distinguishes
    # this cast from the same spell autocast by the pet.
    with world.casts.expect(spell=spell, caster_guid=pet, pet_only=True) as sequence:
        payload = controlled_cast.pet_cast(BitWriter, guid_byte_seq, pet, spell, sequence,
                                           target=target, destination=destination)
        world.send_packet(controlled_cast.PET_CAST_SPELL, payload)
        info.update(request_sent=True, cast_sequence=sequence)
        play._wait(lambda: world.casts.result is not None or play.controlled_guid() != pet, timeout)
        if world.casts.result is not None:
            return {**info, **world.casts.result}
        return dict(info, status="control_lost" if play.controlled_guid() != pet else "timed_out")
