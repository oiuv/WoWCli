"""Interact with Elegon's console, platform, energy charges, and foci."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1008
BOSS, CHARGE, FOCUS = 60410, 60913, 60776
CONSOLE, PLATFORM = 211650, 213526
FOCUS_DEPLETED, PHASE_SHIFTED, RADIATING = 132257, 118921, 118310
TOUCH, TOUCH_VISUAL, OVERCHARGED, OVERCHARGE_DRIVER = 130287, 117874, 117878, 117877
_PLATFORM_AURAS = {TOUCH, TOUCH_VISUAL, OVERCHARGED, OVERCHARGE_DRIVER}
_CENTER = (4023.15, 1907.60, 358.872)
_EDGE = 42.7
_FOCI = {
    "northwest": (4054.24, 1938.86), "north": (4067.13, 1907.75),
    "northeast": (4054.24, 1876.64), "southeast": (3992.02, 1876.64),
    "south": (3979.13, 1907.75), "southwest": (3992.02, 1938.86),
}
_PLATFORM_STATES = {0: "absent", 1: "present"}
_IN_COMBAT = 0x00080000
_GO_UNUSABLE = 0x04 | 0x10
_CONSOLE_RANGE = 3.3
_USAGE = ("usage: elegon status | start | clear-overcharge | charge SPELL_ID [LANE|GUID] | "
          "focus SPELL_ID LANE|GUID | wait-platform present|absent [timeout=SECONDS]")


def _auras(world, guid):
    return {row["spell_id"]: row for _, row in world.play.combat.auras.get(guid, {}).values()}


def _boss(world):
    return world.play.nearest(BOSS, ("unit",), pred=lambda obj: obj.alive())


def _platform(world, state_field):
    obj = world.play.nearest(PLATFORM, ("go",))
    return _PLATFORM_STATES.get(obj.u32(state_field) & 0xFF, "unknown") if obj is not None else "unknown"


def _console(world):
    return world.play.nearest(CONSOLE, ("go",), pred=lambda obj: obj.position() is not None)


def _available(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _focus_lane(obj):
    point = obj.position()
    if point is None:
        return None
    lane, location = min(_FOCI.items(), key=lambda row: math.dist(point[:2], row[1]))
    return lane if max(abs(a - b) for a, b in zip(point[:2], location)) <= 4.0 else None


def _targets(world, target_field):
    play = world.play
    foci = [obj for obj in play.objects_of(FOCUS, ("unit",)) if obj.alive()]
    lanes = {obj.guid: _focus_lane(obj) for obj in foci}
    charges = [(obj, lanes.get(obj.u64(target_field))) for obj in play.objects_of(CHARGE, ("unit",))
               if obj.alive()]
    return {"focus": [(obj, lanes[obj.guid]) for obj in foci], "charge": charges}


def _describe(world, obj, lane):
    point = obj.position()
    return {"guid": str(obj.guid), "lane": lane, "position": point, "health": obj.health,
            "attackable": obj.attackable(),
            "distance": round(math.dist(world.pos, point), 2) if point is not None else None}


def _status(world, state_field, flags_field, target_field):
    targets = _targets(world, target_field)
    console = _console(world)
    boss = _boss(world)
    boss_auras = _auras(world, boss.guid) if boss is not None else {}
    own = _auras(world, world.char_guid)
    overcharge = own.get(OVERCHARGED)
    return {
        "platform": _platform(world, state_field),
        "console": {"guid": str(console.guid), "selectable": not bool(console.u32(flags_field) & _GO_UNUSABLE),
                    "position": console.position()} if console else None,
        "boss": ({"guid": str(boss.guid), "health": boss.health, "max_health": boss.max_health,
                  "attackable": boss.attackable(), "in_combat": bool(boss.unit_flags & _IN_COMBAT),
                  "phase_shifted": PHASE_SHIFTED in boss_auras, "radiating_energies": RADIATING in boss_auras}
                 if boss is not None else None),
        "touch_of_the_titans": TOUCH in own,
        "overcharge_stacks": overcharge["stacks_or_charges"] if overcharge is not None else 0,
        "edge_distance": round(_EDGE - math.dist(world.pos[:2], _CENTER[:2]), 2),
        "charges": [_describe(world, obj, lane) for obj, lane in targets["charge"]],
        "foci": [dict(_describe(world, obj, lane), depleted=FOCUS_DEPLETED in _auras(world, obj.guid))
                 for obj, lane in targets["focus"]],
    }


def _start(world, state_field, flags_field, remaining):
    boss = _boss(world)
    if boss is not None and boss.unit_flags & _IN_COMBAT:
        return {"status": "encounter_active"}
    if boss is not None and boss.attackable() and _platform(world, state_field) == "present":
        return {"status": "already_ready"}
    console = _console(world)
    if console is None:
        return {"status": "console_unavailable"}
    result = {"console_guid": str(console.guid)}

    def ready():
        obj = _boss(world)
        return obj is not None and obj.attackable() and _platform(world, state_field) == "present"

    def point():
        obj = world.play.objs.get(console.guid)
        return obj.position() if obj is not None and not obj.u32(flags_field) & _GO_UNUSABLE else None

    if point() is not None and math.dist(world.pos, point()) > _CONSOLE_RANGE:
        world.play.walk_to(point, _CONSOLE_RANGE, "elegon", ["start"], timeout=remaining(),
                           abort_fn=lambda: not _available(world) or ready(), fail="return", require_path=True)
    if not _available(world):
        return dict(result, status="character_unavailable")
    if not ready() and point() is not None:
        if math.dist(world.pos, point()) > _CONSOLE_RANGE + 0.4:
            return dict(result, status="console_unreachable")
        if not remaining():
            return dict(result, status="timed_out")
        world.gameobject_use(console.guid, report=True)
    world.play._wait(lambda: not _available(world) or ready(), remaining(), step=0.2)
    if ready():
        return dict(result, status="ready")
    return dict(result, status="activation_unconfirmed")


def _clear_overcharge(world, state_field, remaining):
    def clear():
        return _PLATFORM_AURAS.isdisjoint(_auras(world, world.char_guid))

    if clear():
        return {"status": "already_clear"}
    dx, dy = (world.pos[i] - _CENTER[i] for i in (0, 1))
    distance = math.hypot(dx, dy)
    if distance <= _EDGE:
        if _platform(world, state_field) != "present" or abs(world.pos[2] - _CENTER[2]) > 6:
            return {"status": "platform_not_ready"}
        boss = _boss(world)
        if boss is not None and PHASE_SHIFTED in _auras(world, boss.guid):
            return {"status": "platform_retracting"}
        direction = (dx / distance, dy / distance) if distance > 0.01 else (1.0, 0.0)
        edge = (_CENTER[0] + 47.0 * direction[0], _CENTER[1] + 47.0 * direction[1], _CENTER[2])
        outer_ring = (edge[0] - direction[0], edge[1] - direction[1], edge[2])
        landing_path, _ = world.play.nav_path(outer_ring, edge, allow_partial=False)
        if not landing_path or math.dist(landing_path[-1], edge) > 1.0:
            return {"status": "edge_unreachable"}
        landing = landing_path[-1]

        def unsafe():
            boss = _boss(world)
            return (not _available(world) or _platform(world, state_field) != "present"
                    or (boss is not None and PHASE_SHIFTED in _auras(world, boss.guid)))

        def platform_path(start, goal):
            # The game's platform is dynamic. The static mesh can verify the landing on the outer ring.
            if unsafe() or abs(start[2] - goal[2]) > 2.0 or math.dist(start[:2], _CENTER[:2]) > 47.0:
                return None, "platform_unavailable"
            return [goal], "ok"

        world.play.walk_to(lambda: landing, 0.8, "elegon", ["clear-overcharge"], timeout=remaining(),
                           abort_fn=unsafe, fail="return", require_path=True, allow_ground_links=False,
                           pathfinder=platform_path)
        if not _available(world):
            return {"status": "character_unavailable"}
        if math.dist(world.pos[:2], _CENTER[:2]) <= _EDGE:
            return {"status": "platform_retracting" if unsafe() else "edge_unreachable"}

    world.play._wait(lambda: not _available(world) or clear(), min(4.0, remaining()), step=0.1)
    if not _available(world):
        return {"status": "character_unavailable"}
    return {"status": "overcharge_cleared" if clear() else "clear_unconfirmed"}


def _strike(world, action, spell, label, target_field, remaining):
    candidates = [(obj, lane) for obj, lane in _targets(world, target_field)[action]
                  if label in (None, str(obj.guid), lane) and obj.attackable() and obj.position() is not None]
    if not candidates:
        return {"status": "target_unavailable"}
    target, lane = min(candidates, key=lambda row: (math.dist(world.pos, row[0].position()), row[0].guid))
    result = {"target_guid": str(target.guid), "lane": lane}
    world.play.face(target.position())
    if not remaining():
        return dict(result, status="timed_out")
    log = world.combat_log
    after = log.sequence
    cast = world.casts.run(world, spell, target.guid, min(8.0, remaining()))
    result["cast"] = cast
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def defeated_focus():
        obj = world.play.objs.get(target.guid)
        if obj is None or obj.attackable():
            return False
        if FOCUS_DEPLETED in _auras(world, target.guid):
            return True
        boss = _boss(world)
        return boss is not None and PHASE_SHIFTED in _auras(world, boss.guid) and str(target.guid) in cast["hits"]

    def receipt(kind):
        return next((row for row in reversed(log.events) if row["sequence"] > after and row["type"] == kind
                     and row["target_guid"] == str(target.guid) and row["source_guid"] == str(world.char_guid)
                     and (kind == "kill" or row.get("spell_id") == spell)), None)

    def observed():
        if action == "focus":
            return defeated_focus() or receipt("damage")
        return receipt("kill") or receipt("damage")

    world.play._wait(lambda: not _available(world) or observed(), min(2.0, remaining()), step=0.1)
    hit, kill = receipt("damage"), receipt("kill")
    if action == "focus" and defeated_focus():
        status = "focus_depleted"
    elif action == "charge" and (kill or hit and hit["overkill"] > 0):
        status = "charge_destroyed"
    else:
        status = "hit" if hit else "impact_unconfirmed"
    return dict(result, status=status, impact=hit, kill=kill)


def _parse(arguments):
    args = list(arguments)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if not args:
        raise ValueError(_USAGE)
    action = args[0]
    spell, target = None, None
    if action in ("charge", "focus") and (len(args) == 3 or action == "charge" and len(args) == 2):
        if not args[1].isascii() or not args[1].isdecimal() or not 0 < int(args[1]) < 1 << 32:
            raise ValueError(_USAGE)
        spell = int(args[1])
        if len(args) == 3:
            label = args[2].lower()
            if label.replace("-", "") in _FOCI:
                target = label.replace("-", "")
            elif label.isascii() and label.isdecimal() and 0 < int(label) < 1 << 64:
                target = str(int(label))
            else:
                raise ValueError(_USAGE)
    elif action == "wait-platform" and len(args) == 2 and args[1] in _PLATFORM_STATES.values():
        target = args[1]
    elif not (len(args) == 1 and (action in ("start", "clear-overcharge") or action == "status" and timeout is None)):
        raise ValueError(_USAGE)
    return action, spell, target, timeout if timeout is not None else (38.0 if action == "start" else 18.0)


def execute(world, arguments, state_field, flags_field, target_field):
    action, spell, target, timeout = _parse(arguments)
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    else:
        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        if action == "status":
            outcome = {"status": "inside"}
        elif action == "wait-platform":
            world.play._wait(lambda: world.map_id != MAP_ID or _platform(world, state_field) == target,
                             remaining(), step=0.2)
            outcome = {"status": "platform_observed" if world.map_id == MAP_ID and _platform(world, state_field) == target
                       else "platform_unconfirmed", "expected_platform": target}
        elif not _available(world):
            outcome = {"status": "character_unavailable"}
        elif action == "start":
            outcome = _start(world, state_field, flags_field, remaining)
        elif action == "clear-overcharge":
            outcome = _clear_overcharge(world, state_field, remaining)
        else:
            outcome = _strike(world, action, spell, target, target_field, remaining)
        result = (dict(_status(world, state_field, flags_field, target_field), **outcome)
                  if world.map_id == MAP_ID and world.pos is not None else outcome)
    emit_data(world, "elegon_result", dict(result, action=action, map_id=world.map_id))
