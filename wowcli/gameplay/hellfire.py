"""Control Demonology's Hellfire channel and Immolation Aura."""

import math
import time

from wowcli.gameplay import aura_cancel, auras, metamorphosis, reactions
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL, IMMOLATION, AREA_DAMAGE = 1949, 104025, 5857
BASE_RADIUS = 10.0
DEFAULT_TIMEOUT = 6.0
USAGE = ("usage: hellfire on [preview=1] [timeout=SECONDS] [wait=SECONDS] | "
         "hellfire off [preview=1] [timeout=SECONDS] | hellfire status [wait=SECONDS]")


def _state(world, player, fields):
    channel = world.play.cast_control.active
    if channel is not None and channel.spell_id == SPELL and channel.kind == "channel":
        channel = channel.fields()
    else:
        channel = None
    immolation = auras.active_self_aura(world, IMMOLATION)
    hellfire = auras.active_self_aura(world, SPELL)
    effect = immolation or hellfire
    mode = "immolation_aura" if immolation else "channel" if hellfire or channel else None
    maximum = player.fields.get(fields[1] + metamorphosis.FURY_SLOT)
    return {"mode": mode, "channel": channel, "health": player.health,
            "aura": auras.reported_aura(effect) if effect is not None else None,
            "fury": player.fields.get(fields[0] + metamorphosis.FURY_SLOT, 0) if maximum else None,
            "max_fury": maximum}


def _variant(world):
    override = spell_override(world, SPELL)
    if override is None and auras.active_self_aura(world, metamorphosis.OVERRIDES) is not None:
        override = {"spell_id": IMMOLATION, "override_aura_id": metamorphosis.OVERRIDES}
    return override


def _candidates(world, reaction_fields):
    relation = reactions.Reactions(world, reaction_fields)
    enemies = []
    for unit in world.play.objs.values():
        if unit.kind != "unit" or not unit.alive() or not unit.attackable():
            continue
        position = unit.position()
        if position is None:
            continue
        distance = math.dist(world.pos, position)
        if distance <= BASE_RADIUS and relation.describe(unit)["from_you"]["reaction"] != "friendly":
            enemies.append({"guid": str(unit.guid), "entry": unit.entry, "distance_yards": round(distance, 2)})
    return sorted(enemies, key=lambda row: (row["distance_yards"], row["guid"]))


def _observe(world, previous, wait, same_context):
    log, caster = world.combat_log, world.char_guid
    damage = []

    def collect():
        nonlocal previous
        if not same_context():
            return True
        for spell in (AREA_DAMAGE, SPELL, IMMOLATION):
            damage.extend(log.spell_damage_since(caster, spell, previous))
        previous = log.sequence
        return False

    collect()
    if wait:
        world.play._wait(collect, wait, step=0.1)
        collect()
    damage.sort(key=lambda row: row["sequence"])
    return {"enemy_damage": [row for row in damage if row["target_guid"] != str(caster)],
            "self_damage": [row for row in damage if row["target_guid"] == str(caster)],
            "observation_seconds": wait}


def _finish(world, result, player, fields, same_context, status):
    if not same_context():
        return dict(result, status="session_changed")
    after = _state(world, player, fields)
    before_fury, after_fury = result["before"]["fury"], after["fury"]
    return dict(result, status=status, after=after,
                fury_net=after_fury - before_fury if before_fury is not None and after_fury is not None else None)


def _run(world, action, preview, timeout, wait, writer, fields, unit_start, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"action": action, "preview": preview, "request_sent": False}
    if player is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    before = _state(world, player, fields)
    result["before"] = before
    if action == "status":
        if wait:
            result.update(_observe(world, world.combat_log.sequence, wait, same_context))
        status = "active" if _state(world, player, fields)["mode"] else "inactive"
        return _finish(world, result, player, fields, same_context, status)

    if action == "off":
        if before["mode"] is None:
            return dict(result, status="already_inactive")
        if preview:
            return dict(result, status="ready")
        deadline = time.monotonic() + timeout
        if before["mode"] == "channel":
            stopped = play.cast_control.cancel(world, SPELL, timeout=timeout)
        else:
            def send(spell):
                world.send_packet(aura_cancel.CANCEL_AURA, aura_cancel.encode_request(writer, caster, spell))

            stopped = aura_cancel.cancel(world, caster, str(IMMOLATION), send, same_context, timeout=timeout)
        result.update(cancellation=stopped, request_sent=stopped["request_sent"])
        if same_context() and stopped["request_sent"]:
            play._wait(lambda: not same_context() or _state(world, player, fields)["mode"] is None,
                       max(0.0, deadline - time.monotonic()), step=0.05)
        status = "stopped" if stopped["request_sent"] and _state(world, player, fields)["mode"] is None else stopped["status"]
        return _finish(world, result, player, fields, same_context, status)

    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if before["mode"] is not None:
        return dict(result, status="already_active")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    override = _variant(world)
    spell = override["spell_id"] if override is not None else SPELL
    if spell not in (SPELL, IMMOLATION):
        return dict(result, status="unexpected_variant", spell_id=spell, override=override)
    cost = play.combat.spell_costs.estimate_action(world, SPELL, unit_start, override)
    result.update(spell_id=spell, mode="immolation_aura" if spell == IMMOLATION else "channel",
                  base_radius_yards=BASE_RADIUS, cost=cost)
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(result, status="insufficient_power")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready", candidates=_candidates(world, reaction_fields))

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, caster, timeout, check_cooldown=True, fallback_override=override)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != spell:
        return dict(result, status="unexpected_variant")
    play._wait(lambda: not same_context() or _state(world, player, fields)["mode"] == result["mode"],
               max(0.0, deadline - time.monotonic()), step=0.05)
    started = same_context() and _state(world, player, fields)["mode"] == result["mode"]
    if started and wait:
        result.update(_observe(world, cast["combat_log_sequence"], wait, same_context))
    return _finish(world, result, player, fields, same_context, "started" if started else "activation_unconfirmed")


def execute(world, args, positional, options, writer, fields, unit_start, reaction_fields):
    if len(positional) != 1 or len(args) != len(positional) + len(options):
        raise ValueError(USAGE)
    action = positional[0]
    allowed = {"on": {"preview", "wait", "timeout"}, "off": {"preview", "timeout"}, "status": {"wait"}}.get(action)
    if allowed is None or options.keys() - allowed or options.get("preview", "1") != "1":
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("hellfire expects a positive timeout and a nonnegative finite wait")
    if "preview" in options and "wait" in options:
        raise ValueError("use wait when casting or observing an active effect")
    result = _run(world, action, "preview" in options, timeout, wait, writer, fields, unit_start, reaction_fields)
    emit_data(world, "hellfire", result)
