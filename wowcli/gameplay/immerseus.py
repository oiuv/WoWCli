"""Play and observe Immerseus's split phase in Siege of Orgrimmar."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1136
IMMERSEUS, SHA_PUDDLE, CONTAMINATED_PUDDLE = 71543, 71603, 71604
SPLIT, SUBMERGED = 143020, 139832
PURIFIED, CONGEALING = 143523, 143540
SHA_RESIDUE, PURIFIED_RESIDUE = 143459, 143524
ENERGY = 3
IN_COMBAT = 0x00080000
_CONTACT_RADIUS = 20.0
_USAGE = "usage: immerseus status | damage SPELL_ID [GUID] | heal SPELL_ID [GUID] | wait-reform [timeout=SECONDS]"


def _aura(world, guid, spell):
    return next((row for _, row in world.play.combat.auras.get(guid, {}).values() if row["spell_id"] == spell), None)


def _stacks(world, guid, spell):
    aura = _aura(world, guid, spell)
    return aura["stacks_or_charges"] if aura is not None else 0


def _boss(world):
    return world.play.nearest(IMMERSEUS, ("unit",), pred=lambda obj: obj.position() is not None)


def _corruption(world, boss, power_field):
    if boss is None:
        return None
    # Immerseus uses the first unit power slot for energy. Object fields also cover initial visibility.
    value = boss.u32(power_field, None)
    if value is None:
        value = world.play.combat.power.get(boss.guid, {}).get(ENERGY)
    return value if value is not None and 0 <= value <= 100 else None


def _puddles(world):
    return sorted((obj for entry in (SHA_PUDDLE, CONTAMINATED_PUDDLE)
                   for obj in world.play.objects_of(entry, ("unit",)) if obj.alive() and obj.position() is not None),
                  key=lambda obj: (math.dist(world.pos, obj.position()), obj.guid))


def _phase(world, boss, puddles):
    if boss is None:
        return "split" if puddles else "unobserved"
    if _aura(world, boss.guid, SPLIT) or _aura(world, boss.guid, SUBMERGED):
        return "split"
    if not boss.attackable():
        return "locked"
    return "combat" if boss.unit_flags & IN_COMBAT else "ready"


def _describe(world, puddle, boss):
    pos = puddle.position()
    distance = math.dist(world.pos, pos)
    to_boss = math.dist(pos[:2], boss.position()[:2]) if boss is not None else None
    return {"guid": str(puddle.guid), "entry": puddle.entry, "position": pos, "health": puddle.health,
            "max_health": puddle.max_health, "distance": round(distance, 2),
            "distance_to_boss": round(to_boss, 2) if to_boss is not None else None,
            "purified": _aura(world, puddle.guid, PURIFIED) is not None,
            "congealing_stacks": _stacks(world, puddle.guid, CONGEALING)}


def _status(world, power_field):
    boss = _boss(world)
    puddles = _puddles(world)
    return {"phase": _phase(world, boss, puddles), "corruption": _corruption(world, boss, power_field),
            "boss": {"guid": str(boss.guid), "position": boss.position(), "health": boss.health,
                     "max_health": boss.max_health} if boss else None,
            "puddles": [_describe(world, obj, boss) for obj in puddles],
            "sha_residue_stacks": _stacks(world, world.char_guid, SHA_RESIDUE),
            "purified_residue": _aura(world, world.char_guid, PURIFIED_RESIDUE) is not None}


def _available(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _cast_at_puddle(world, action, spell, requested, remaining):
    play = world.play
    boss = _boss(world)
    puddles = _puddles(world)
    if _phase(world, boss, puddles) != "split":
        return {"status": "split_inactive"}
    entry = SHA_PUDDLE if action == "damage" else CONTAMINATED_PUDDLE
    puddle = next((obj for obj in puddles if obj.entry == entry and (requested is None or obj.guid == requested)
                   and (obj.attackable() if action == "damage" else _aura(world, obj.guid, PURIFIED) is None)
                   and (boss is None or math.dist(obj.position()[:2], boss.position()[:2]) > _CONTACT_RADIUS)), None)
    if puddle is None:
        return {"status": "puddle_unavailable"}
    guid = puddle.guid
    combat = world.combat_log
    after = combat.sequence
    source, target = str(world.char_guid), str(guid)
    health_before = puddle.health
    result = {"puddle_guid": target, "health_before": health_before}
    play.face(puddle.position())
    if not remaining():
        return dict(result, status="timed_out")
    cast = world.casts.run(world, spell, guid, min(remaining(), 10.0))
    result["cast"] = cast
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def receipt(kind):
        return next((row for row in reversed(combat.events) if row["sequence"] > after and row["type"] == kind
                     and row["source_guid"] == source and row["target_guid"] == target
                     and (kind == "kill" or row.get("spell_id") == spell)), None)

    play._wait(lambda: not _available(world) or receipt(action) or receipt("kill"), min(2.5, remaining()), step=0.1)
    if action == "heal" and receipt("heal") is not None:
        # The encounter checks for full health on a 500 ms periodic aura.
        play._wait(lambda: not _available(world) or guid not in play.objs or _aura(world, guid, PURIFIED),
                   min(0.8, remaining()), step=0.1)
    current = play.objs.get(guid)
    impact = receipt(action)
    killed = receipt("kill")
    if action == "damage" and (killed or (impact and impact.get("overkill", 0) > 0)):
        status = "destroyed"
    elif impact is None:
        status = "impact_unconfirmed"
    elif not impact["effective_amount"]:
        status = "no_effect"
    elif action == "damage":
        status = "damaged"
    else:
        status = "purified" if _aura(world, guid, PURIFIED) else "healed"
    return dict(result, status=status, impact=impact, kill=killed,
                health_after=current.health if current is not None else None)


def _wait_reform(world, power_field, remaining):
    play = world.play
    boss = _boss(world)
    if boss is None or _phase(world, boss, _puddles(world)) != "split":
        return {"status": "split_inactive"}
    before = _corruption(world, boss, power_field)

    def reformed():
        current = play.objs.get(boss.guid)
        return (current is not None and current.alive() and current.attackable()
                and not (_aura(world, boss.guid, SPLIT) or _aura(world, boss.guid, SUBMERGED)))

    play._wait(lambda: not _available(world) or reformed(), remaining(), step=0.2)
    now = _corruption(world, play.objs.get(boss.guid), power_field)
    if not _available(world):
        status = "character_unavailable"
    else:
        status = "reformed" if reformed() else "reform_unconfirmed"
    return {"status": status, "corruption_before": before, "corruption_after": now,
            "corruption_removed": max(0, before - now) if status == "reformed" and None not in (before, now) else None}


def _positive(text, limit):
    if not text.isdecimal() or not 0 < int(text) < limit:
        raise ValueError(_USAGE)
    return int(text)


def execute(world, arguments, power_field):
    args = list(arguments)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if not args or args[0] not in ("status", "damage", "heal", "wait-reform"):
        raise ValueError(_USAGE)
    action = args[0]
    targets_puddle = action in ("damage", "heal")
    if len(args) not in ((2, 3) if targets_puddle else (1,)) or (action == "status" and timeout is not None):
        raise ValueError(_USAGE)
    spell = _positive(args[1], 1 << 32) if targets_puddle else None
    target = _positive(args[2], 1 << 64) if len(args) == 3 else None

    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    elif action == "status":
        result = dict(_status(world, power_field), status="inside")
    elif not _available(world):
        result = {"status": "character_unavailable"}
    else:
        deadline = time.monotonic() + (timeout if timeout is not None else 16.0 if targets_puddle else 90.0)

        def remaining():
            return max(0.0, deadline - time.monotonic())

        outcome = (_cast_at_puddle(world, action, spell, target, remaining) if targets_puddle
                   else _wait_reform(world, power_field, remaining))
        result = dict(_status(world, power_field), **outcome) if world.map_id == MAP_ID and world.pos is not None else outcome
    emit_data(world, "immerseus_result", dict(result, action=action, map_id=world.map_id))
