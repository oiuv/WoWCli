"""Aim and cast Demonology's Void Ray, with realm hit and Fury receipts."""

import math
import time

from wowcli.gameplay import auras, metamorphosis, reactions, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


BASE = metamorphosis.FEL_FLAME
SPELL = metamorphosis.VOID_RAY
BASE_COST = 40
RADIUS = 20.0
CONE_DEGREES = 60.0
NEAR_RANGE = 3.0
DEFAULT_TIMEOUT = 6.0
USAGE = "usage: void-ray [TARGET] [preview=1] [timeout=SECONDS]"


def _geometry(origin, facing, position, target_reach, caster_reach):
    distance = math.dist(origin, position)
    dx, dy = position[0] - origin[0], position[1] - origin[1]
    angle = abs(math.remainder(math.atan2(dy, dx) - facing, math.tau))
    near = math.hypot(dx, dy) - caster_reach - target_reach <= NEAR_RANGE
    in_arc = angle <= math.radians(CONE_DEGREES / 2) or (near and angle <= math.pi / 2)
    return distance, angle, distance < RADIUS + target_reach and in_arc


def _candidates(world, origin, facing, player, relation):
    enemies = []
    for unit in world.play.objs.values():
        if unit.kind != "unit" or not unit.alive() or not unit.attackable():
            continue
        position = unit.position()
        if position is None:
            continue
        distance, angle, inside = _geometry(origin, facing, position, unit.combat_reach, player.combat_reach)
        if not inside:
            continue
        observed = relation.describe(unit)
        if observed["attack_restrictions"] or observed["from_you"]["reaction"] == "friendly":
            continue
        enemies.append({"guid": str(unit.guid), "entry": unit.entry,
                        "distance_yards": round(distance, 2), "angle_degrees": round(math.degrees(angle), 2)})
    return sorted(enemies, key=lambda row: (row["distance_yards"], row["guid"]))


def _observe(world, hits, checkpoint, deadline, same_context):
    damage = {}
    settled = None

    def collect():
        nonlocal settled
        if not same_context():
            return True
        damage.update(world.combat_log.direct_spell_damage(world.char_guid, SPELL, hits, checkpoint))
        if not hits <= damage.keys():
            return False
        now = time.monotonic()
        settled = now if settled is None else settled
        return now - settled >= 0.2

    world.play._wait(collect, max(0.0, deadline - time.monotonic()), step=0.05)
    return list(damage.values())


def _run(world, token, preview, timeout, unit_start, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player, origin = play.me(), world.pos
    result = {"spell_id": SPELL, "requested_spell_id": BASE, "preview": preview,
              "request_sent": False, "facing_sent": False}
    if (player is None or map_id is None or origin is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if player.shapeshift_form != metamorphosis.FORM:
        return dict(result, status="metamorphosis_required")
    if BASE not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    override = spell_override(world, BASE)
    if override is None and auras.active_self_aura(world, metamorphosis.OVERRIDES) is not None:
        override = {"spell_id": SPELL, "override_aura_id": metamorphosis.OVERRIDES}
    if override is None or override["spell_id"] != SPELL:
        return dict(result, status="void_ray_override_unavailable", override=override)

    facing = world.orientation
    relation = reactions.Reactions(world, reaction_fields)
    if token is not None:
        guid = targeting.resolve(world, token)
        anchor = play.objs.get(guid)
        if anchor is None:
            return dict(result, status="target_not_visible")
        if anchor.kind != "unit" or not anchor.alive() or not anchor.attackable():
            return dict(result, status="invalid_target")
        observed = relation.describe(anchor)
        if observed["attack_restrictions"] or observed["from_you"]["reaction"] == "friendly":
            return dict(result, status="friendly_or_restricted_target")
        position = anchor.position()
        if position is None:
            return dict(result, status="position_unavailable")
        distance = math.dist(origin, position)
        result.update(aim_target_guid=str(guid), aim_distance_yards=round(distance, 2))
        if distance >= RADIUS + anchor.combat_reach:
            return dict(result, status="out_of_range")
        facing = math.atan2(position[1] - origin[1], position[0] - origin[0]) % math.tau
    if facing is None:
        return dict(result, status="facing_unavailable")

    fury_field = unit_start + 0x01A + metamorphosis.FURY_SLOT
    max_fury = player.fields.get(unit_start + 0x020 + metamorphosis.FURY_SLOT)
    before = player.fields.get(fury_field, 0) if max_fury else None
    cost = play.combat.spell_costs.estimate_action(world, BASE, unit_start, override)
    result.update(map_id=map_id, origin=origin, facing=facing, radius_yards=RADIUS, cone_degrees=CONE_DEGREES,
                  cost=cost, fury_before=before, base_fury_cost=BASE_COST)
    if cost.get("status") == "estimated":
        sufficient = cost.get("sufficient")
    else:
        sufficient = before >= BASE_COST if before is not None else None
    if sufficient is False:
        return dict(result, status="insufficient_fury")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if token is not None and play.control.movement.suspended(world):
        return dict(result, status="facing_blocked")
    if preview:
        return dict(result, status="ready", visible_candidates=_candidates(world, origin, facing, player, relation))

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    if token is not None and (world.orientation is None or abs(math.remainder(facing - world.orientation, math.tau)) > 0.001):
        world.move_face(facing)
        result["facing_sent"] = True
    deadline = time.monotonic() + timeout
    checkpoint = world.combat_log.sequence
    cast = world.casts.run(world, BASE, None, timeout, check_cooldown=True, fallback_override=override)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != SPELL:
        return dict(result, status="unexpected_variant")

    hits = set(cast["hits"]) - {str(caster)}
    damage = _observe(world, hits, checkpoint, deadline, same_context) if hits else []
    if not same_context():
        return dict(result, status="session_changed")
    power = cast.get("power_after")
    after_cast = power["current"] if power and power["type"] == metamorphosis.FURY_POWER else None
    after = player.fields.get(fury_field, 0) if max_fury else None
    status = "hit" if damage else "impact_unconfirmed" if hits else "no_hits"
    return dict(result, status=status, hit_guids=sorted(hits), damage=damage, fury_after_cast=after_cast,
                fury_observed=after, fury_net=after - before if before is not None and after is not None else None)


def execute(world, args, positional, options, unit_start, reaction_fields):
    if (len(positional) > 1 or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("void-ray timeout must be finite and positive")
    token = positional[0] if positional else None
    result = _run(world, token, "preview" in options, timeout, unit_start, reaction_fields)
    emit_data(world, "void_ray", result)
