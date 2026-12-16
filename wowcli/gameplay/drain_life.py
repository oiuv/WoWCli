"""Channel Drain Life on a hostile target and observe its combat receipts."""

import math
import time

from wowcli.gameplay import auras, combat_log, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL, SOULBURN_DRAIN, DEMON_DRAIN = 689, 89420, 103990
SOULBURN_OVERRIDE, DEMON_OVERRIDE = 93312, 103965
HEAL, FURY, FURY_POWER = 89653, 104314, 15
HARVEST_LIFE, HARVEST_TALENT = 108371, 19281
GLYPH, GLYPH_ID = 63302, 755
MODES = {SPELL: "normal", SOULBURN_DRAIN: "soulburn", DEMON_DRAIN: "metamorphosis"}
RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: drain-life TARGET|@target [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _watch(world, target, spell, activity, checkpoint, wait, same_context):
    play, log, caster = world.play, world.combat_log, str(world.char_guid)
    damage, heals, fury = [], [], []
    end, ended_at = "window_elapsed", None

    def sample():
        nonlocal checkpoint, end, ended_at
        if not same_context():
            end = "session_changed"
            return True
        for row in log.events:
            if row["sequence"] <= checkpoint or row["source_guid"] != caster:
                continue
            if (row["type"] == "damage" and row["method"] == "periodic" and row["spell_id"] == spell
                    and row["target_guid"] == target):
                damage.append(row)
            elif row["type"] == "heal" and row["spell_id"] == HEAL and row["target_guid"] == caster:
                heals.append(row)
            elif (row["type"] == "energize" and row["spell_id"] == FURY and row["power_type"] == FURY_POWER
                  and row["target_guid"] == caster):
                fury.append(row)
        checkpoint = log.sequence
        if activity.outcome is None:
            return False
        # Damage and healing from the final tick can follow the channel-end packet.
        now = time.monotonic()
        ended_at = now if ended_at is None else ended_at
        end = activity.outcome
        return now - ended_at >= 0.25

    play._wait(sample, wait, step=0.05)
    return {"end_reason": end, "damage": damage, "effective_damage": sum(event["effective_amount"] for event in damage),
            "heals": heals, "healing": combat_log.healing_totals(heals), "fury_events": fury,
            "demonic_fury_generated": sum(event["amount"] for event in fury)}


def _run(world, token, preview, timeout, wait, fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"requested_spell_id": SPELL, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or world.pos is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    active = play.cast_control.active
    if active is not None:
        return dict(result, status="busy_casting", activity=active.fields())

    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry)
    if guid == caster or target.kind not in ("unit", "player") or not target.attackable():
        return dict(result, status="invalid_target")
    if not target.alive():
        return dict(result, status="target_dead")
    if reactions.Reactions(world, fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")

    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    limits = spell_info.range_bounds(distance, me.combat_reach + target.combat_reach, 0, RANGE, target.entry)
    fallback = None
    for aura_id, replacement in ((SOULBURN_OVERRIDE, SOULBURN_DRAIN), (DEMON_OVERRIDE, DEMON_DRAIN)):
        if auras.active_self_aura(world, aura_id) is not None:
            fallback = {"spell_id": replacement, "override_aura_id": aura_id}
            break
    override = spell_override(world, SPELL) or fallback
    expected = override["spell_id"] if override else SPELL
    layout = play.talent_layout
    group = layout.groups[layout.active_group] if layout and layout.active_group is not None else None
    harvest_selected = auras.active_self_aura(world, HARVEST_LIFE) is not None or (
        HARVEST_TALENT in group.talent_ids if group is not None else None)
    glyph_active = auras.active_self_aura(world, GLYPH) is not None or (
        GLYPH_ID in group.glyph_ids if group is not None else None)
    result.update(spell_id=expected, mode=MODES.get(expected), range=limits, distance_yards=round(distance, 2),
                  harvest_life_selected=harvest_selected, glyph_active=glyph_active,
                  health_before={"current": me.health, "max": me.max_health})
    if expected not in MODES:
        return dict(result, status="unsupported_variant")
    if preview:
        if limits["status"] != "in_range":
            return dict(result, status="out_of_range")
        cooldown = play.combat.blocking_cooldown(caster, spell_id=expected, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    checkpoint, previous_channel = world.combat_log.sequence, play.cast_control.ended_channel
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True, fallback_override=fallback)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    spell = cast["spell_id"]
    result.update(spell_id=spell, mode=MODES.get(spell))
    if spell not in MODES:
        return dict(result, status="unexpected_variant")
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    activity = None

    def started():
        nonlocal activity
        if not same_context():
            return True
        for current in (play.cast_control.active, play.cast_control.ended_channel):
            if (current is not None and current is not previous_channel and current.kind == "channel"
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
    effect = auras.observed_aura(play.combat.auras.get(guid, {}), spell, caster)
    result.update(status=activity.outcome or "channeling", activity=activity.fields(),
                  target_aura=auras.reported_aura(effect) if effect is not None else None)
    if wait:
        result["observation"] = _watch(world, str(guid), spell, activity, checkpoint, wait, same_context)
        if same_context():
            result["health_after"] = {"current": me.health, "max": me.max_health}
    return result


def execute(world, args, positional, options, fields):
    preview = "preview" in options
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or (preview and "wait" in options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not all(math.isfinite(value) for value in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError(USAGE)
    emit_data(world, "drain_life", _run(world, positional[0], preview, timeout, wait, fields))
