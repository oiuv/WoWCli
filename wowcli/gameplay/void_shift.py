"""Preview and confirm a Priest's Void Shift health exchange."""

import math
import time

from wowcli.gameplay import group_healing, spell_info, targeting
from wowcli.session import emit_data


SPELL = 108968
TRANSFER = 118594
FLOOR = 25.0
FRIENDLY_RANGE = {"min": 0., "max": 40.}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: void-shift TARGET [preview=1] [timeout=SECONDS]"


def _health(unit):
    return {"current": unit.health, "maximum": unit.max_health}


def _project(priest, ally):
    priest_pct = 100 * priest["current"] / priest["maximum"]
    ally_pct = 100 * ally["current"] / ally["maximum"]
    if priest_pct > ally_pct:
        ally_pct = max(ally_pct, FLOOR)
    else:
        priest_pct = max(priest_pct, FLOOR)
    return {"caster": int(priest["maximum"] * ally_pct / 100),
            "target": int(ally["maximum"] * priest_pct / 100)}


def _effects(log, checkpoint, caster, target):
    caster_guid, target_guid = str(caster), str(target)
    return [row for row in log.events
            if row["sequence"] > checkpoint and row["spell_id"] == TRANSFER
            and row["source_guid"] == caster_guid and row["target_guid"] in {caster_guid, target_guid}
            and row["type"] in ("damage", "heal")]


def _from_effects(before, roles, events):
    roles_by_guid = {guid: key for key, guid in roles.items()}
    values = {}
    for row in events:
        key = roles_by_guid[row["target_guid"]]
        amount = row["effective_amount"]
        if row["type"] == "damage":
            amount = -amount
        values[key] = values.get(key, before[key]["current"]) + amount
    return {key: max(0, min(value, before[key]["maximum"])) for key, value in values.items()}


def _confirmed(projected, after, from_effects):
    return all(any(abs(value - expected) <= 1 for value in (after[key]["current"], from_effects.get(key))
                   if value is not None) for key, expected in projected.items())


def _run(world, token, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    guid = targeting.resolve(world, token)
    if guid == caster:
        return dict(result, status="self_target")
    target = play.objs.get(guid)
    if target is None or target.kind != "player":
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if guid not in group_healing.group_members(world):
        return dict(result, status="outside_group")
    if not target.alive():
        return dict(result, status="target_dead")
    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    bounds = spell_info.range_bounds(math.dist(world.pos, position), me.combat_reach + target.combat_reach,
                                     0, FRIENDLY_RANGE, target.entry)
    result["range"] = bounds
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    before = {"caster": _health(me), "target": _health(target)}
    if any(row["maximum"] <= 0 for row in before.values()):
        return dict(result, status="health_unavailable")
    projected = _project(before["caster"], before["target"])
    result.update(before=before, projected_health=projected, lower_percentage_floor=FLOOR)
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    log = world.combat_log
    checkpoint = log.sequence
    deadline = time.monotonic() + timeout

    def context_status():
        if (world.play is not play or world.char_guid != caster or world.map_id != map_id
                or play.pending_worldport is not None):
            return "session_changed"
        if play.objs.get(guid) is not target:
            return "target_left_view"
        return None

    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if status := context_status():
        return dict(result, status=status)
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    roles = {"caster": str(caster), "target": str(guid)}
    expected = {key for key in roles if abs(before[key]["current"] - projected[key]) > 1}
    effects = []
    after, from_effects = {}, {}
    unchanged_until = min(deadline, time.monotonic() + 0.35)

    def updated():
        return all(before[key]["current"] != after[key]["current"] for key in expected)

    def observed():
        nonlocal effects, after, from_effects
        if context_status():
            return True
        effects = _effects(log, checkpoint, caster, guid)
        after = {"caster": _health(me), "target": _health(target)}
        from_effects = _from_effects(before, roles, effects)
        if not expected and not effects:
            return time.monotonic() >= unchanged_until
        return expected.issubset(from_effects) and updated()

    play._wait(observed, max(0., deadline - time.monotonic()), step=0.05)
    if status := context_status():
        return dict(result, status=status)
    if expected.issubset(from_effects) and updated() and _confirmed(projected, after, from_effects):
        status = "confirmed" if effects else "no_change"
    else:
        status = "effect_observed" if effects else "unconfirmed"
    return dict(result, status=status, after=after, health_from_effects=from_effects, effects=effects)


def execute(world, args, positional, options):
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("void-shift requires a finite positive timeout")
    emit_data(world, "void_shift", _run(world, positional[0], "preview" in options, timeout))
