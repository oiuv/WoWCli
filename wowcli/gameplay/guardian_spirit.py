"""Cast Guardian Spirit and observe its rescue heal on the same player."""

import math
import time

from wowcli.gameplay import auras, spell_info, targeting
from wowcli.session import emit_data


SPELL = 47788
RESCUE_HEAL = 48153
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: guardian-spirit NAME_OR_GUID|@party1|self [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _observe_rescue(world, unit, applied, checkpoint, wait, context_status):
    guid = str(unit.guid)
    combat = world.play.combat
    log = world.combat_log
    heal = None
    ended = None
    remaining = auras.reported_aura(applied)["remaining_ms"]
    # Give the heal a short window to arrive after aura removal.
    if remaining is not None:
        wait = min(wait, remaining / 1000 + 0.5)

    def ready():
        nonlocal heal, ended
        if context_status():
            return True
        current = auras.observed_aura(combat.auras.get(unit.guid, {}), SPELL, applied[2]["caster_guid"])
        aura_ended = (current is None or current[:2] != applied[:2]
                      or auras.reported_aura(current)["remaining_ms"] == 0)
        for event in reversed(log.events):
            if event["sequence"] <= checkpoint:
                break
            if (event["type"] == "heal" and event["method"] == "spell" and event["spell_id"] == RESCUE_HEAL
                    and event["source_guid"] == guid and event["target_guid"] == guid):
                heal = event
                break
        if not aura_ended:
            return False
        if ended is None:
            ended = time.monotonic()
        return heal is not None or time.monotonic() - ended >= 0.5

    world.play._wait(ready, wait, step=0.05)
    status = context_status()
    if status:
        return {"status": status}
    if ended is not None and heal is not None:
        return {"status": "triggered", "heal": heal}
    return {"status": "aura_ended" if ended is not None else "unconfirmed"}


def _cast(world, token, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or world.pos is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    position = world.pos if guid == caster else unit.position()
    if position is None:
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if guid == caster:
        result["target_name"] = world.char_name
    else:
        group = world.party.group
        member = next((row for row in group["members"] if row["guid"] == str(guid)), None) if group else None
        if member is None:
            return dict(result, status="outside_group")
        result["target_name"] = member["name"]
    if not unit.alive():
        return dict(result, status="target_dead")

    reach = me.combat_reach + unit.combat_reach
    bounds = spell_info.range_bounds(math.dist(world.pos, position), reach, 0, FRIENDLY_RANGE, SPELL)
    result["range"] = bounds
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def current_aura():
        return auras.observed_aura(play.combat.auras.get(guid, {}), SPELL, caster)

    def context_status():
        if world.play is not play or world.char_guid != caster or world.map_id != map_id:
            return "session_changed"
        if play.objs.get(guid) is not unit:
            return "target_left_view"
        return None

    before = current_aura()
    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if status := context_status():
        return dict(result, status=status)
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    applied = None

    def aura_arrived():
        nonlocal applied
        if context_status():
            return True
        applied = current_aura()
        return auras.observed_change(before, applied) is not None

    seen = play._wait(aura_arrived, max(0.0, deadline - time.monotonic()), step=0.05)
    if status := context_status():
        return dict(result, status=status)
    if not seen:
        return dict(result, status="aura_unconfirmed")
    result.update(status="applied", aura=auras.reported_aura(applied))
    if wait:
        result["rescue"] = _observe_rescue(world, unit, applied, checkpoint, wait, context_status)
    return result


def execute(world, args, positional, options):
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("guardian-spirit requires a finite positive timeout and a finite nonnegative wait")
    emit_data(world, "guardian_spirit", _cast(world, positional[0], "preview" in options, timeout, wait))
