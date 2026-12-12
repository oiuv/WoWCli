"""Follow Garalon's Pheromones and attack his legs."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1009
BOSS, BODY, LEG, TRAIL = 62164, 63191, 63053, 63021
PHEROMONES, PUNGENCY, BROKEN_LEG, BROKEN_LEG_VISUAL = 122835, 123081, 122786, 123500
UNDER_BODY, FURY = 124068, 122754
LEGS = {
    "front-right": (122757, 123235),
    "front-left": (123424, 123423),
    "back-left": (123425, 123426),
    "back-right": (123427, 123428),
}
_SEATS = ((16.5, -12.5), (16.5, 12.5), (-22.5, -15.0), (-22.5, 15.0))
_IN_COMBAT = 0x00080000
_CRUSH_RADIUS = 14.3
_PASS_DISTANCE = 4.1
_WEAK_POINT_RADIUS = 12.0
_USAGE = ("usage: garalon status | handoff ALLY | aim LEG | break SPELL_ID [LEG] | "
          "wait-repair LEG [timeout=SECONDS], with LEG a leg name or GUID")


def _auras(world, guid):
    return {row["spell_id"]: (seen, row) for seen, row in world.play.combat.auras.get(guid, {}).values()}


def _stack(auras, spell):
    return auras[spell][1]["stacks_or_charges"] if spell in auras else 0


def _boss(world):
    return world.play.nearest(BOSS, ("unit",), pred=lambda obj: obj.alive() and obj.position() is not None)


def _available(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _player(world, guid):
    obj = world.play.objs.get(guid)
    return obj if obj is not None and obj.kind == "player" and obj.alive() else None


def _members(world):
    party = world.party.group
    names = {world.char_guid: None}
    if party:
        names.update((int(row["guid"]), row["name"]) for row in party["members"])
    return names


def _party_state(world):
    members = []
    for guid, name in _members(world).items():
        obj = _player(world, guid)
        if obj is None:
            continue
        own = _auras(world, guid)
        pungency = own.get(PUNGENCY)
        remaining = None
        if pungency and pungency[1]["remaining_ms"] is not None:
            remaining = max(0, pungency[1]["remaining_ms"] - int((time.monotonic() - pungency[0]) * 1000))
        members.append({"guid": str(guid), "name": name, "position": obj.position(),
                        "carrying_pheromones": PHEROMONES in own, "pungency": _stack(own, PUNGENCY),
                        "pungency_remaining_ms": remaining})
    return members


def _leg_position(boss, leg):
    attachment = leg.seated_transport
    if boss is not None and attachment is not None and attachment[0] == boss.guid and 0 <= attachment[1] < len(_SEATS):
        x, y, z = boss.position()
        forward, left = _SEATS[attachment[1]]
        heading = boss.spline.heading_at(time.time(), boss.o) if boss.spline is not None else boss.o
        cosine, sine = math.cos(heading), math.sin(heading)
        return x + forward * cosine - left * sine, y + forward * sine + left * cosine, z
    return leg.position()


def _legs(world):
    boss = _boss(world)
    for obj in world.play.objects_of(LEG, ("unit",)):
        if not obj.alive():
            continue
        auras = _auras(world, obj.guid)
        name = next((label for label, (aura, _) in LEGS.items() if aura in auras), None)
        yield obj, name, _leg_position(boss, obj), BROKEN_LEG_VISUAL in auras


def _select_leg(world, label, *, attackable=False):
    rows = [(obj, name, point, broken) for obj, name, point, broken in _legs(world)
            if (label is None or label in (name, str(obj.guid)))
            and (not attackable or obj.attackable() and not broken) and point is not None]
    return min(rows, key=lambda row: (math.dist(world.pos, row[2]), row[0].guid)) if rows else None


def _status(world):
    boss = _boss(world)
    actors = _party_state(world)
    own = _auras(world, world.char_guid)
    boss_auras = _auras(world, boss.guid) if boss else {}
    body = world.play.nearest(BODY, ("unit",), pred=lambda obj: obj.alive())
    legs = []
    for obj, label, point, broken in _legs(world):
        legs.append({"guid": str(obj.guid), "name": label, "position": point, "attackable": obj.attackable(),
                     "health": obj.health, "broken": broken,
                     "weak_point_active": label is not None and LEGS[label][1] in own})
    trails = [{"guid": str(obj.guid), "position": obj.position()}
              for obj in world.play.objects_of(TRAIL, ("unit",)) if obj.position() is not None]
    return {"boss": {"guid": str(boss.guid), "position": boss.position(), "health": boss.health,
                     "in_combat": bool(boss.unit_flags & _IN_COMBAT), "fury": _stack(boss_auras, FURY),
                     "broken_legs": _stack(boss_auras, BROKEN_LEG)} if boss else None,
            "body_guid": str(body.guid) if body else None, "under_body": UNDER_BODY in own,
            "carriers": [member["guid"] for member in actors if member["carrying_pheromones"]],
            "party": actors, "legs": legs, "trails": trails}


def _clear_path(world, start, end):
    path, status = world.play.nav_path(start, end, allow_partial=False)
    boss = _boss(world)
    if path is None or boss is None:
        return None, status
    center = boss.position()
    # Check segments against the body even when both endpoints are clear.
    for a, b in zip([start, *path], path):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length_sq = dx * dx + dy * dy
        if length_sq == 0:
            continue
        f = max(0.0, min(1.0, ((center[0] - a[0]) * dx + (center[1] - a[1]) * dy) / length_sq))
        if math.hypot(a[0] + f * dx - center[0], a[1] + f * dy - center[1]) < _CRUSH_RADIUS:
            return None, "crosses_body"
    return path, status


def _handoff(world, name, remaining):
    other = next((guid for guid, text in _members(world).items()
                  if name == str(guid) or text and name.casefold() == text.casefold()), None)
    if other is None or other == world.char_guid or _player(world, other) is None:
        return {"status": "ally_unavailable"}
    own_carrier = PHEROMONES in _auras(world, world.char_guid)
    other_carrier = PHEROMONES in _auras(world, other)
    if own_carrier == other_carrier:
        return {"status": "handoff_unavailable"}
    old, new = (world.char_guid, other) if own_carrier else (other, world.char_guid)
    result = {"old_carrier_guid": str(old), "new_carrier_guid": str(new)}

    def transferred():
        return (all(_player(world, guid) is not None for guid in (old, new))
                and PHEROMONES not in _auras(world, old) and PHEROMONES in _auras(world, new))

    def target():
        obj = _player(world, other)
        boss = _boss(world)
        if obj is None or boss is None:
            return None
        point = obj.position()
        center = boss.position()
        if point is None or math.dist(point[:2], center[:2]) < _CRUSH_RADIUS:
            return None
        dx, dy = world.pos[0] - point[0], world.pos[1] - point[1]
        distance = math.hypot(dx, dy)
        if distance <= _PASS_DISTANCE:
            return world.pos
        mark = (point[0] + _PASS_DISTANCE * dx / distance, point[1] + _PASS_DISTANCE * dy / distance, point[2])
        return mark if math.dist(mark[:2], center[:2]) >= _CRUSH_RADIUS else None

    def ambiguous():
        origin = _player(world, old)
        point = origin.position() if origin is not None else None
        return point is not None and any(
            obj.guid not in (old, new) and obj.kind == "player" and obj.alive() and obj.position() is not None
            and math.dist(point, obj.position()) < 5.0 for obj in world.play.objs.values())

    if ambiguous():
        return dict(result, status="handoff_ambiguous")
    if target() is None:
        return dict(result, status="handoff_position_unavailable")
    movement = "held_position"
    if target() != world.pos:
        movement = world.play.walk_to(
            target, 0.45, "garalon", ["handoff", name], timeout=remaining(),
            abort_fn=lambda: not _available(world) or transferred() or ambiguous(),
            fail="return", require_path=True, allow_ground_links=False, pathfinder=lambda a, b: _clear_path(world, a, b),
        )
    world.play._wait(lambda: not _available(world) or transferred() or ambiguous(), min(4.0, remaining()), step=0.1)
    confirmed = transferred()
    if confirmed and movement == "abort":
        movement = "stopped_at_handoff"
    return dict(result, status="handoff_confirmed" if confirmed else "handoff_unconfirmed", movement=movement)


def _aim(world, label, remaining):
    entry = _select_leg(world, label, attackable=True)
    if entry is None:
        return {"status": "leg_unavailable"}
    leg, name, _, _ = entry
    if name is None:
        return {"status": "weak_point_unobserved", "target_guid": str(leg.guid)}
    result = {"target_guid": str(leg.guid), "leg": name}

    def ready():
        return LEGS[name][1] in _auras(world, world.char_guid) and UNDER_BODY not in _auras(world, world.char_guid)

    def point():
        boss = _boss(world)
        obj = world.play.objs.get(leg.guid)
        if boss is None or obj is None or not obj.attackable():
            return None
        leg_point = _leg_position(boss, obj)
        if leg_point is None:
            return None
        center = boss.position()
        dx, dy = leg_point[0] - center[0], leg_point[1] - center[1]
        distance = math.hypot(dx, dy)
        if distance < _CRUSH_RADIUS:
            return None
        return leg_point[0] + 3 * dx / distance, leg_point[1] + 3 * dy / distance, leg_point[2]

    movement = "held_position"
    if not ready():
        if point() is None:
            return dict(result, status="weak_point_unreachable")
        movement = world.play.walk_to(
            point, 2.0, "garalon", ["aim", label], timeout=remaining(),
            abort_fn=lambda: not _available(world) or ready(), fail="return", require_path=True,
            allow_ground_links=False, pathfinder=lambda a, b: _clear_path(world, a, b),
        )
        world.play._wait(lambda: not _available(world) or ready(), min(3.0, remaining()), step=0.1)
    confirmed = ready()
    if confirmed and movement == "abort":
        movement = "stopped_at_weak_point"
    return dict(result, status="weak_point_ready" if confirmed else "weak_point_unconfirmed", movement=movement)


def _break(world, spell, label, remaining):
    entry = _select_leg(world, label, attackable=True)
    if entry is None:
        return {"status": "leg_unavailable"}
    obj, name, point, _ = entry
    result = {"target_guid": str(obj.guid), "leg": name}
    world.play.face(point)
    budget = remaining()
    if budget <= 0:
        return dict(result, status="timed_out")
    cast = world.casts.run(world, spell, obj.guid, min(8.0, budget))
    result["cast"] = cast
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def broken():
        target = world.play.objs.get(obj.guid)
        return target is not None and not target.attackable() and BROKEN_LEG_VISUAL in _auras(world, obj.guid)

    hit = str(obj.guid) in cast["hits"]
    if hit:
        world.play._wait(lambda: not _available(world) or broken(), min(1.5, remaining()), step=0.1)
    return dict(result, status="leg_broken" if broken() else "hit" if hit else "impact_unconfirmed")


def _wait_repair(world, label, remaining):
    entry = _select_leg(world, label)
    if entry is None:
        return {"status": "leg_unavailable"}
    obj, name, _, broken = entry
    result = {"target_guid": str(obj.guid), "leg": name}
    if not broken:
        return dict(result, status="leg_intact")

    def repaired():
        target = world.play.objs.get(obj.guid)
        return target is not None and target.attackable() and BROKEN_LEG_VISUAL not in _auras(world, obj.guid)

    world.play._wait(lambda: world.map_id != MAP_ID or repaired(), remaining(), step=0.2)
    return dict(result, status="leg_repaired" if repaired() else "repair_unconfirmed")


def _parse(args):
    args = list(args)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if not args:
        raise ValueError(_USAGE)
    action = args[0]
    spell = label = None
    if action == "break" and len(args) in (2, 3):
        if not args[1].isascii() or not args[1].isdecimal() or not 0 < int(args[1]) < 1 << 32:
            raise ValueError(_USAGE)
        spell = int(args[1])
        label = args[2] if len(args) == 3 else None
    elif action in ("aim", "handoff", "wait-repair") and len(args) == 2:
        label = args[1]
    elif action != "status" or len(args) != 1 or timeout is not None:
        raise ValueError(_USAGE)
    if label is not None and action != "handoff" and label not in LEGS:
        if not label.isascii() or not label.isdecimal() or not 0 < int(label) < 1 << 64:
            raise ValueError(_USAGE)
        label = str(int(label))
    return action, spell, label, timeout if timeout is not None else (42.0 if action == "wait-repair" else 20.0)


def execute(world, args):
    action, spell, label, timeout = _parse(args)
    if world.map_id != MAP_ID:
        outcome = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        outcome = {"status": "character_unavailable"}
    else:
        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        if action == "status":
            outcome = {"status": "inside"}
        elif action == "wait-repair":
            outcome = _wait_repair(world, label, remaining)
        elif not _available(world):
            outcome = {"status": "character_unavailable"}
        elif _boss(world) is None:
            outcome = {"status": "boss_unavailable"}
        elif action == "aim":
            outcome = _aim(world, label, remaining)
        elif action == "break":
            outcome = _break(world, spell, label, remaining)
        else:
            outcome = _handoff(world, label, remaining)
        if world.map_id == MAP_ID and world.pos is not None:
            outcome = dict(_status(world), **outcome)
    emit_data(world, "garalon_result", dict(outcome, action=action, map_id=world.map_id))
