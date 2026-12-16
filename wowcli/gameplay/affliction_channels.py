"""Channel Affliction spells and distinguish their observed damage and resource effects."""

import math
import time

from wowcli.gameplay import auras, reactions, spell_info, targeting
from wowcli.session import emit_data


DRAIN_SOUL, MALEFIC_GRASP = 1120, 103103
SPELLS = {"drain-soul": DRAIN_SOUL, "malefic-grasp": MALEFIC_GRASP}
CHANNEL_SHARD, DEATH_SHARDS = 87388, 95810
DOT_TRIGGERS = {980: 131737, 146739: 131740, 30108: 131736, 27243: 132566}
TRIGGERED_DOTS = frozenset(DOT_TRIGGERS.values())
SHARD_POWER, SHARD_SLOT = 7, 1
RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: {verb} TARGET [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _vitals(unit, drains_soul):
    health, maximum = unit.health, unit.max_health
    result = {"health": health, "max_health": maximum}
    if drains_soul:
        result["below_execute_threshold"] = health < maximum // 5 if maximum else None
    return result


def _owned_dots(slots, caster):
    active = []
    for spell_id, trigger in DOT_TRIGGERS.items():
        observed = auras.observed_aura(slots, spell_id, caster)
        if observed is not None:
            aura = auras.reported_aura(observed)
            if aura["remaining_ms"] != 0:
                active.append(dict(aura, triggered_spell_id=trigger))
    return active


def _shards(unit, fields):
    return {"current": unit.fields.get(fields[0] + SHARD_SLOT), "maximum": unit.fields.get(fields[1] + SHARD_SLOT)}


def _watch(world, target, activity, checkpoint, wait, same_context):
    play, log, caster = world.play, world.combat_log, str(world.char_guid)
    guid = str(target.guid)
    drains_soul = activity.spell_id == DRAIN_SOUL
    damage, triggered, shard_events = [], [], []
    kill = ended_at = None
    end = "window_elapsed"

    def sample():
        nonlocal checkpoint, kill, end, ended_at
        if not same_context():
            end = "session_changed"
            return True
        for row in log.events:
            if row["sequence"] <= checkpoint:
                continue
            if row["target_guid"] == guid and row["type"] == "kill":
                kill = kill or row
            if row["source_guid"] != caster:
                continue
            if row["target_guid"] == guid and row["type"] == "damage":
                if row["spell_id"] == activity.spell_id and row["method"] == "periodic":
                    damage.append(row)
                elif row["spell_id"] in TRIGGERED_DOTS and row["method"] == "spell":
                    triggered.append(row)
            if (drains_soul and row["target_guid"] == caster and row["type"] == "energize"
                    and row["spell_id"] in (CHANNEL_SHARD, DEATH_SHARDS) and row["power_type"] == SHARD_POWER):
                shard_events.append(row)
        checkpoint = log.sequence
        if activity.outcome is None:
            return False
        now = time.monotonic()
        ended_at = now if ended_at is None else ended_at
        end = activity.outcome
        # The kill's resource packet can arrive after the channel-end packet.
        return now - ended_at >= 0.25

    play._wait(sample, wait, step=0.05)
    visible = same_context() and play.objs.get(target.guid) is target
    dead = (kill is not None or any(row["overkill"] > 0 for row in damage + triggered)
            or (visible and not target.alive()))
    result = {
        "end_reason": end, "damage_ticks": damage, "triggered_damage": triggered,
        "effective_channel_damage": sum(row["effective_amount"] for row in damage),
        "effective_triggered_damage": sum(row["effective_amount"] for row in triggered),
        "target_state": "dead" if dead else "alive" if visible else "not_visible",
        "target_after": _vitals(target, drains_soul) if visible else None, "kill": kill,
    }
    if drains_soul:
        result.update(
            shard_events=shard_events,
            reported_shard_units=sum(row["amount"] for row in shard_events),
            reported_death_shard_units=sum(row["amount"] for row in shard_events if row["spell_id"] == DEATH_SHARDS),
        )
    return result


def _run(world, spell, token, preview, timeout, wait, power_fields, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    drains_soul = spell == DRAIN_SOUL
    result = {"spell_id": spell, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    active = play.cast_control.active
    if active is not None:
        return dict(result, status="busy_casting", activity=active.fields())
    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry)
    if target.kind != "unit" or not target.attackable():
        return dict(result, status="invalid_target")
    if not target.alive():
        return dict(result, status="target_dead")
    if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + target.combat_reach, 0, RANGE, target.entry)
    slots = play.combat.auras.get(guid, {})
    before = _shards(me, power_fields) if drains_soul else None
    result.update(target_before=_vitals(target, drains_soul), range=bounds, distance_yards=round(distance, 2))
    if drains_soul:
        result["shards_before"] = before
    else:
        result["eligible_dots"] = _owned_dots(slots, caster)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    checkpoint, previous = world.combat_log.sequence, play.cast_control.ended_channel
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != spell:
        return dict(result, status="unexpected_variant")
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    activity = None

    def started():
        nonlocal activity
        if not same_context():
            return True
        for current in (play.cast_control.active, play.cast_control.ended_channel):
            if (current is not None and current is not previous and current.kind == "channel"
                    and current.matches(spell, cast["cast_sequence"])):
                activity = current
                activity.sequence = cast["cast_sequence"]
                return True
        return False

    play._wait(started, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    if activity is None:
        return dict(result, status="channel_unconfirmed")
    aura = auras.observed_aura(play.combat.auras.get(guid, {}), spell, caster)
    result.update(status=activity.outcome or "channeling", activity=activity.fields(),
                  target_aura=auras.reported_aura(aura) if aura is not None else None)
    if wait:
        result["observation"] = _watch(world, target, activity, checkpoint, wait, same_context)
        if drains_soul and same_context():
            after = _shards(me, power_fields)
            result["shards_after"] = after
            if after["current"] is not None and before["current"] is not None:
                result["net_shard_units"] = after["current"] - before["current"]
    return result


def execute(world, verb, args, positional, options, power_fields, reaction_fields):
    preview = "preview" in options
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or set(options) - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or (preview and "wait" in options)):
        raise ValueError(USAGE.format(verb=verb))
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not all(math.isfinite(s) for s in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError(USAGE.format(verb=verb))
    result = _run(world, SPELLS[verb], positional[0], preview, timeout, wait, power_fields, reaction_fields)
    emit_data(world, verb.replace("-", "_"), result)
