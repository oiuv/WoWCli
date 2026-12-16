"""Place Rain of Fire and observe its area, channel, and damage."""
import math
import struct

from wowcli.gameplay import auras, casting, reactions, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL = 5740
DESTRUCTION = 104232
AFTERMATH = 109784
TICKS = {SPELL: 42223, DESTRUCTION: 104233}
BASE_RADIUS = 8.0
CAST_RANGE = 35.0
EMBER_SLOT = 3
DEFAULT_TIMEOUT = 8.0
DEFAULT_WAIT = 2.5
USAGE = ("usage: rain-of-fire status | rain-of-fire TARGET|at=X,Y,Z "
         "[preview=1] [wait=SECONDS] [timeout=SECONDS]")


def _variant(world):
    override = spell_override(world, SPELL)
    if override is None and auras.active_self_aura(world, AFTERMATH) is not None:
        override = {"spell_id": DESTRUCTION, "override_aura_id": AFTERMATH}
    return override


def _areas(world, unit_start):
    rows = {}
    for obj in world.play.objs.values():
        if obj.kind != "dynobj" or obj.u64(unit_start) != world.char_guid:
            continue
        spell = obj.u32(unit_start + 3)
        if spell not in TICKS:
            continue
        radius, = struct.unpack("<f", struct.pack("<I", obj.u32(unit_start + 4)))
        guid = str(obj.guid)
        rows[guid] = {"guid": guid, "spell_id": spell, "center": obj.position(),
                      "radius_yards": radius if math.isfinite(radius) and radius > 0 else None}
    return rows


def _channel(play):
    activity = play.cast_control.active
    if activity is not None and activity.kind == "channel" and activity.spell_id in TICKS:
        return activity.fields()
    return None


def _candidates(world, center, fields):
    relations = reactions.Reactions(world, fields)
    rows = []
    for obj in world.play.objs.values():
        if obj.kind != "unit" or not obj.alive() or not obj.attackable():
            continue
        position = obj.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if distance <= BASE_RADIUS and relations.describe(obj)["from_you"]["reaction"] != "friendly":
            rows.append({"guid": str(obj.guid), "entry": obj.entry, "distance_yards": round(distance, 2)})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _damage_since(log, caster, tick, previous):
    rows = []
    for row in reversed(log.events):
        if row["sequence"] <= previous:
            break
        if row["type"] == "damage" and row["spell_id"] == tick and row["source_guid"] == caster:
            rows.append(row)
    return list(reversed(rows))


def _run(world, token, center, preview, timeout, wait, unit_start, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"preview": preview, "request_sent": False}
    if (player is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    existing = _areas(world, unit_start)
    if token is None and center is None:
        return dict(result, status="observed", areas=list(existing.values()), channel=_channel(play))
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    override = _variant(world)
    spell = override["spell_id"] if override else SPELL
    if spell not in TICKS:
        return dict(result, status="unexpected_variant", spell_id=spell, override=override)
    result.update(spell_id=spell, tick_spell_id=TICKS[spell],
                  mode="ground" if spell == DESTRUCTION else "channel",
                  map_id=map_id, base_radius_yards=BASE_RADIUS, cast_range_yards=CAST_RANGE)

    if token is not None:
        guid = targeting.resolve(world, token)
        anchor = play.objs.get(guid)
        if anchor is None or anchor.kind not in ("unit", "player"):
            return dict(result, status="anchor_not_visible")
        center = world.pos if guid == caster else anchor.position()
        if center is None:
            return dict(result, status="position_unavailable")
        result["anchor_guid"] = str(guid)
    distance = math.dist(world.pos, center)
    result.update(center=center, distance_yards=round(distance, 2))
    if distance >= CAST_RANGE:
        return dict(result, status="out_of_range")

    cost = play.combat.spell_costs.estimate_action(world, SPELL, unit_start, override)
    result["cost"] = cost
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(result, status="insufficient_power")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready", candidates=_candidates(world, center, reaction_fields))

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    ember_field = unit_start + 0x01A + EMBER_SLOT
    before = player.fields.get(ember_field) if spell == DESTRUCTION else None
    cast = world.casts.run(world, SPELL, None, timeout, destination=center, check_cooldown=True,
                           fallback_override=override)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != spell:
        return dict(result, status="unexpected_variant")

    log, caster_guid, tick = world.combat_log, str(caster), TICKS[spell]
    previous = cast["combat_log_sequence"]
    damage, areas, channel = [], {}, None

    def observe():
        nonlocal previous, channel
        if not same_session():
            return True
        damage.extend(_damage_since(log, caster_guid, tick, previous))
        previous = log.sequence
        areas.update((guid, row) for guid, row in _areas(world, unit_start).items()
                     if guid not in existing and row["spell_id"] == spell)
        if channel is None:
            channel = _channel(play)
        return False

    observe()
    if wait:
        play._wait(observe, wait, step=0.1)
    if not same_session():
        return dict(result, status="session_changed")
    observe()
    result.update(damage=damage, observation_seconds=wait, areas=list(areas.values()),
                  preexisting_area_guids=list(existing), channel=channel, channel_active=_channel(play))
    if spell == DESTRUCTION:
        after = player.fields.get(ember_field)
        result.update(ember_units_before=before, ember_units_observed=after,
                      ember_net_units=after - before if before is not None and after is not None else None)
    status = "damage_observed" if damage else "placed" if areas else "cast_confirmed"
    return dict(result, status=status)


def execute(world, args, positional, options, unit_start, reaction_fields):
    if args == ["status"]:
        result = _run(world, None, None, False, DEFAULT_TIMEOUT, 0, unit_start, reaction_fields)
    else:
        if (len(positional) + ("at" in options) != 1 or len(args) != len(positional) + len(options)
                or options.keys() - {"at", "preview", "timeout", "wait"} or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
        wait = float(options.get("wait", DEFAULT_WAIT))
        if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
            raise ValueError("rain-of-fire timeout must be positive and wait must be nonnegative and finite")
        token = positional[0] if positional else None
        center = casting.ground_destination(options["at"]) if "at" in options else None
        result = _run(world, token, center, "preview" in options, timeout, wait, unit_start, reaction_fields)
    emit_data(world, "rain_of_fire", result)
