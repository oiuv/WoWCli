"""Link a druid to a teammate and identify skills from the two realm auras."""

import math
import struct
import time

from wowcli.gameplay import auras, specializations, spell_info, targeting
from wowcli.session import emit_data


SPELL = 110309
PARTNER_AURAS = frozenset((110478, 110479, 110482, 110483, 110484,
                           110485, 110486, 110488, 110490, 110491))
CAST_RANGE = {"min": 0.0, "max": 30.0}
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: symbiosis [NAME_OR_GUID|@party1 [preview=1] [timeout=SECONDS]]"


def _active(world, guid, aura_ids, caster=None):
    slots = world.play.combat.auras.get(guid, {})
    for slot, (stamp, row) in slots.items():
        if row["spell_id"] not in aura_ids or (caster is not None and row["caster_guid"] != str(caster)):
            continue
        current = auras.reported_aura((slot, stamp, row))
        if current["remaining_ms"] == 0:
            continue
        amounts = current["effect_amounts"]
        value = float(amounts[0]) if amounts and current["effect_mask"] & 1 else 0.0
        borrowed = int(value) if value.is_integer() and 0 < value <= 0xFFFFFFFF else None
        name = None
        if borrowed is not None:
            try:
                record = world.client_catalog.lookup("spell", borrowed)
                name = record["name"] if record else None
            except (OSError, ValueError, struct.error):
                pass
        yield {"guid": str(guid), "caster_guid": current["caster_guid"], "aura_id": current["spell_id"],
               "remaining_ms": current["remaining_ms"], "borrowed_spell_id": borrowed,
               "borrowed_spell_name": name}


def _source(world, guid):
    return next(_active(world, guid, (SPELL,), guid), None)


def _pair(world, source, partner):
    return {"druid": _source(world, source),
            "partner": next(_active(world, partner, PARTNER_AURAS, source), None)}


def snapshot(world):
    guid, play = world.char_guid, world.play
    links = []
    if own := _source(world, guid):
        roster = world.party.group
        partner = next((aura for member in roster["members"] if member["guid"] != str(guid)
                        and int(member["guid"]) in play.objs
                        for aura in _active(world, int(member["guid"]), PARTNER_AURAS, guid)), None) if roster else None
        links.append({"druid": own, "partner": partner})
    for aura in _active(world, guid, PARTNER_AURAS):
        caster = int(aura["caster_guid"])
        links.append({"druid": _source(world, caster) if caster in play.objs else None, "partner": aura})
    baseline = guid in play.combat.complete_auras
    return {"guid": str(guid), "status": "observed" if links else "inactive" if baseline else "not_observed",
            "links": links, "baseline_received": baseline}


def _link(world, token, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or world.pos is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if _source(world, caster) is not None:
        return dict(result, status="already_linked", state=snapshot(world))
    if play.talent_layout is not None and not specializations.active_specialization(play.talent_layout):
        return dict(result, status="specialization_required")

    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None or target.kind != "player" or (position := target.position()) is None:
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if guid == caster:
        return dict(result, status="self_target")
    roster = world.party.group
    if not roster or not any(member["guid"] == str(guid) for member in roster["members"]):
        return dict(result, status="outside_group")
    if not target.alive():
        return dict(result, status="target_dead")
    bounds = spell_info.range_bounds(math.dist(world.pos, position),
                                     me.combat_reach + target.combat_reach, 0, CAST_RANGE, target.entry)
    result["range"] = bounds
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if preview:
        return dict(result, status="ready")

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    def linked():
        pair = _pair(world, caster, guid)
        return all(aura and aura["borrowed_spell_id"] for aura in pair.values())

    play._wait(lambda: not same_session() or play.objs.get(guid) is not target or linked(),
               max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not target:
        return dict(result, status="target_left_view")
    pair = _pair(world, caster, guid)
    return dict(result, status="linked" if all(aura and aura["borrowed_spell_id"] for aura in pair.values())
                else "link_unconfirmed", **pair)


def execute(world, args, positional, options):
    if not args:
        emit_data(world, "symbiosis_state", snapshot(world))
        return
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("symbiosis timeout must be finite and positive")
    emit_data(world, "symbiosis_result", _link(world, positional[0], "preview" in options, timeout))
