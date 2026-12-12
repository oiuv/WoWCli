"""Track and play Blade Lord Ta'yak's normal and storm phases."""

import math
import time
from itertools import product

from wowcli.session import emit_data


MAP_ID, BOSS = 1009, 62543
MARK, STRIKE, WIND_STEP, ASSAULT, INTENSIFY = 123017, 122994, 123180, 123474, 123471
STORM, STORM_DAMAGE, GALE = 123814, 124785, 123633
GALE_STALKER = 63292
TEMPEST = (62908, 64573)
STORM_TORNADOES = (63278, 63299, 63300, 63301, 63302, 63303)
STORM_VEHICLES = (*STORM_TORNADOES, 63567)
_NORTH = (-2119.072, 379.372, 422.162)
_SOUTH = (-2119.072, 184.985, 422.162)
_MIDPOINT = (_NORTH[1] + _SOUTH[1]) / 2
_STEP_SECONDS = 0.25
# Stay inside the strip where Gale Winds does not force movement.
_HALL_MIN, _HALL_MAX = -2128.9, -2109.7
_TORNADO_CLEARANCE = 4.0
_STACK_RANGE = 2.0
_SPREAD_RANGE = 10.0
_USAGE = ("usage: tayak status | spread | stack | cross "
          "(actions accept timeout=SECONDS)")


def _from_tayak(guid):
    # The instructors use the same Wind Step, Assault, and Unseen Strike spells.
    return (int(guid or 0) >> 32) & 0xFFFFF == BOSS


def _auras(world, guid):
    now = time.monotonic()
    active = {}
    for seen, aura in world.play.combat.auras.get(guid, {}).values():
        remaining = aura.get("remaining_ms")
        if remaining is not None and remaining <= (now - seen) * 1000:
            continue
        spell, caster = aura["spell_id"], aura.get("caster_guid")
        if spell in (MARK, WIND_STEP, ASSAULT) and not _from_tayak(caster):
            # spell_tayak_wind_step_eff has the affected player apply the bleed.
            # A self-cast aura can omit the caster GUID in SMSG_AURA_UPDATE.
            if spell != WIND_STEP or caster not in (None, str(guid)):
                continue
        active[spell] = seen, aura
    return active


def _stacks(auras, spell):
    return auras[spell][1]["stacks_or_charges"] if spell in auras else 0


def _boss(world):
    return world.play.nearest(BOSS, ("unit",), pred=lambda obj: obj.alive())


def _present(world):
    return (world.map_id == MAP_ID and world.pos is not None and world.play.pending_worldport is None
            and not world.play.is_dead())


def _mobile(world):
    play = world.play
    return (_present(world) and not (play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _units(world, entries):
    return [obj for entry in entries for obj in world.play.objects_of(entry, ("unit",)) if obj.alive()]


def _party(world):
    group = world.party.group or {}
    yield world.char_guid, world.char_name, world.pos
    for row in group.get("members", ()):
        guid = int(row["guid"])
        obj = world.play.objs.get(guid)
        if guid != world.char_guid and obj is not None and obj.kind == "player" and obj.alive():
            point = obj.position()
            if point is not None:
                yield guid, row["name"], point


def _mark(world):
    for guid, name, point in _party(world):
        mark = _auras(world, guid).get(MARK)
        if mark:
            return guid, name, point, mark[0], mark[1]
    return None


def _boss_end(boss):
    if boss is None:
        return None
    for end in (_NORTH, _SOUTH):
        if math.dist(boss.position(), end) <= 12:
            return end
    return None


def _storm(world, boss):
    # Lingering Gale Winds can outlive an evade. A visible reset boss wins.
    if boss is not None and boss.max_health and boss.health == boss.max_health:
        return False, None
    # The long hall can put the boss out of object range. Active winds face the
    # starting end, and storm tornadoes travel from the boss towards the players.
    winds = {_SOUTH if obj.o % math.tau < 3 else _NORTH
             for obj in world.play.objects_of(GALE_STALKER, ("unit",))
             if GALE in _auras(world, obj.guid)}
    if len(winds) == 1:
        return True, winds.pop()

    if boss is not None and not ({STORM, STORM_DAMAGE} & _auras(world, boss.guid).keys()):
        return False, None
    end = _boss_end(boss)
    if end is not None:
        return True, end

    tornado_ends = set()
    now = time.time()
    for tornado in _units(world, STORM_TORNADOES):
        spline = tornado.spline
        if spline is not None and spline.end_t() > now:
            travel_y = spline.pts[-1][1] - spline.pts[0][1]
            if abs(travel_y) >= 90:
                tornado_ends.add(_NORTH if travel_y < 0 else _SOUTH)
    if len(tornado_ends) == 1:
        return True, tornado_ends.pop()
    return bool(winds or tornado_ends or boss), None


def _status(world, target_field):
    boss = _boss(world)
    storm, end = _storm(world, boss)
    mark = _mark(world)
    party = []
    for guid, name, point in _party(world):
        auras = _auras(world, guid)
        party.append({"guid": str(guid), "name": name, "position": point,
                      "wind_step_bleed": WIND_STEP in auras, "overwhelming_assault": _stacks(auras, ASSAULT),
                      "unseen_strike_marked": MARK in auras})
    return {"boss": {"guid": str(boss.guid), "position": boss.position(), "health": boss.health,
                     "max_health": boss.max_health, "target_guid": str(boss.u64(target_field) or "") or None,
                     "intensify": _stacks(_auras(world, boss.guid), INTENSIFY)} if boss else None,
            "phase": "storm" if storm else "normal" if boss else None,
            "storm_end": "north" if end == _NORTH else "south" if end == _SOUTH else None,
            "marked_guid": str(mark[0]) if mark else None, "party": party,
            "tornadoes": [{"guid": str(obj.guid), "entry": obj.entry, "position": obj.position(),
                           "moving": obj.spline is not None and obj.spline.end_t() > time.time()}
                          for obj in _units(world, (*TEMPEST, *STORM_TORNADOES))]}


def _route(world, start, end, entries):
    points, result = world.play.nav_path(start, end, allow_partial=False)
    if not points:
        return None, result
    hazards = _units(world, entries)
    now, seconds = time.time(), 0.0
    speed = max(1.0, world.play.run_speed())
    for a, b in zip([start, *points], points):
        width = math.dist(a, b)
        steps = max(1, math.ceil(width / 1.5))
        for i in range(steps + 1):
            ratio = i / steps
            point = tuple(x + (y - x) * ratio for x, y in zip(a, b))
            t = now + seconds + width * ratio / speed
            if any(math.dist(point, obj.position(t)) < _TORNADO_CLEARANCE + 0.7 for obj in hazards):
                return None, "tornado_on_route"
        seconds += width / speed
    return points, result


def _close_to_tornado(world, entries):
    return any(math.dist(world.pos, obj.position()) < _TORNADO_CLEARANCE + 0.6
               for obj in _units(world, entries))


def _spread(world, remaining):
    def crowded():
        return any(guid != world.char_guid and math.dist(world.pos, point) < _SPREAD_RANGE
                   for guid, _, point in _party(world))

    if _mark(world) is not None:
        return {"status": "stack_required"}
    if not crowded():
        return {"status": "spread", "movement": "held_position"}
    start = world.pos
    for radius, angle in product((11, 17), range(0, 360, 45)):
        x = start[0] + radius * math.cos(math.radians(angle))
        y = start[1] + radius * math.sin(math.radians(angle))
        goal = (x, y, start[2])
        if any(guid != world.char_guid and math.dist(goal, point) < _SPREAD_RANGE + 1
               for guid, _, point in _party(world)):
            continue
        path, _ = _route(world, start, goal, TEMPEST)
        if not path:
            continue
        movement = world.play.walk_to(lambda: goal, .8, "tayak", ["spread"], timeout=remaining(),
                                      abort_fn=lambda: not _mobile(world) or _mark(world) is not None
                                      or _close_to_tornado(world, TEMPEST),
                                      fail="return", require_path=True, allow_ground_links=False,
                                      pathfinder=lambda a, b: _route(world, a, b, TEMPEST))
        return {"status": "spread" if _mobile(world) and not crowded() else "spread_unconfirmed",
                "destination": goal, "movement": movement}
    return {"status": "spread_route_unavailable"}


def _stack(world, remaining):
    world.play._wait(lambda: not _mobile(world) or _mark(world) is not None or _storm(world, _boss(world))[0],
                     remaining(), step=.08)
    mark = _mark(world)
    if not _mobile(world) or mark is None:
        return {"status": "mark_unavailable"}
    target, name, _, seen, _ = mark
    result = {"marked_guid": str(target), "marked_name": name}
    origin = world.combat_log.sequence

    def at():
        current = _mark(world) if _mobile(world) else None
        return current[2] if current is not None and (current[0], current[3]) == (target, seen) else None

    movement = "held_position"
    position = at()
    if target != world.char_guid and position is not None and math.dist(world.pos, position) > _STACK_RANGE:
        movement = world.play.walk_to(at, _STACK_RANGE, "tayak", ["stack"], timeout=remaining(),
                                      abort_fn=lambda: at() is None or _close_to_tornado(world, TEMPEST),
                                      fail="return", require_path=True, allow_ground_links=False,
                                      pathfinder=lambda a, b: _route(world, a, b, TEMPEST))
    party = {str(guid) for guid, _, _ in _party(world)}

    def hits():
        return {row["target_guid"]: row["effective_amount"] for row in world.combat_log.events
                if row["sequence"] > origin and row["type"] == "damage" and row.get("spell_id") == STRIKE
                and _from_tayak(row["source_guid"]) and row["target_guid"] in party}

    def shared():
        receipts = hits()
        return str(world.char_guid) in receipts and len(receipts) >= 2

    world.play._wait(lambda: not _present(world) or shared(), min(5.6, remaining()), step=.08)
    return dict(result, movement=movement, strike_hits=hits(),
                status="strike_shared" if shared() else "strike_unconfirmed")


def _storm_vehicle(world):
    if world.play.vehicle:
        vehicle = world.play.objs.get(world.play.vehicle_guid)
        if vehicle is not None and vehicle.entry in STORM_VEHICLES:
            return vehicle
    return None


def _wind_tracks(tornadoes, end, now):
    # The next tornado appears after two seconds and cannot use the last lane.
    # Reserve its two possible spawn lanes before the new spline arrives.
    newest = max((obj.spline for obj in tornadoes if obj.spline and obj.spline.end_t() > now),
                 key=lambda spline: spline.t0, default=None)
    for tick in range(1, 10):
        arrival = now + tick * _STEP_SECONDS
        departure = arrival + _STEP_SECONDS
        swept = []
        for obj in tornadoes:
            if obj.spline is not None and obj.spline.end_t() < arrival:
                continue
            x, y, _ = obj.position(arrival)
            _, next_y, _ = obj.position(departure)
            swept.append((x, min(y, next_y), max(y, next_y)))
        if newest is not None and departure >= newest.t0 + 1.85:
            source_x, source_y, _ = newest.pts[0]
            elapsed = departure - newest.t0 - 1.85
            front = source_y + math.copysign(10 * elapsed, _MIDPOINT - end[1])
            for lane in (end[0] - 6.7, end[0], end[0] + 6.7):
                if abs(source_x - lane) > 3:
                    swept.append((lane, min(source_y, front), max(source_y, front)))
        yield swept


def _storm_step(start, end, speed, tornadoes, clearance, now):
    """Plan two seconds ahead and take only the first step before observing again."""
    stride = speed * _STEP_SECONDS
    forward = math.copysign(stride, end[1] - start[1])

    def position(cell):
        return start[0] + cell[0] * stride, start[1] + cell[1] * forward

    # Each grid cell retains the best progress score and the first step to it.
    frontier = {(0, 0): (0, None)}
    for swept in _wind_tracks(tornadoes, end, now):
        reachable = {}
        for (col, row), (score, first) in frontier.items():
            for cell in ((col, row + 1), (col - 1, row), (col + 1, row), (col, row)):
                x, _ = position(cell)
                if not _HALL_MIN <= x <= _HALL_MAX:
                    continue
                if cell not in reachable or reachable[cell][0] < score:
                    reachable[cell] = score, first or cell
        for cell, (score, first) in reachable.items():
            x, y = position(cell)
            distance = min((math.hypot(x - tx, max(lo - y, y - hi, 0))
                            for tx, lo, hi in swept if lo - clearance < y < hi + clearance), default=clearance)
            # Prefer a safe sidestep or a pause to gaining ground under a tornado.
            penalty = 200 * max(0.0, clearance - distance) ** 2
            reachable[cell] = score - math.dist((x, y), end[:2]) - penalty, first
        frontier = reachable

    def rank(cell):
        return frontier[cell][0] - 2 * math.dist(position(cell), end[:2])

    step = frontier[max(frontier, key=rank)][1]
    if step == (0, 0):
        return None
    return (*position(step), start[2])


def _walk_hall(world, end, remaining):
    play = world.play
    correction = play.pos_corrected
    mover = play.me()
    # Server spell 124258 uses a 3.5 yd radius plus player reach. Leave room
    # for movement between the 100 ms ride checks and the next position packet.
    clearance = 3.5 + (mover.combat_reach if mover and mover.combat_reach else 1.5) + .7
    steps = 0
    moving = False
    try:
        while remaining() >= _STEP_SECONDS and _mobile(world) and not play.rooted:
            start = world.pos
            speed = play.run_speed()
            if speed <= 0 or math.dist(start, end) <= 7:
                break
            if not _HALL_MIN <= start[0] <= _HALL_MAX or _storm(world, _boss(world))[1] != end:
                break
            goal = _storm_step(start, end, speed, _units(world, STORM_TORNADOES), clearance, time.time())
            if goal is None:
                break
            path, _ = play.nav_path(start, goal, allow_partial=False)
            if not path or math.dist(path[-1][:2], goal[:2]) > .2 or abs(path[-1][2] - start[2]) > 2:
                break
            heading = math.atan2(goal[1] - start[1], goal[0] - start[0]) % math.tau
            if not moving:
                world.move_forward(start, heading, start=True)
                moving = True
            world.pump(_STEP_SECONDS)
            if not _mobile(world) or play.rooted or play.pos_corrected != correction or play.run_speed() < speed:
                break
            world.move_forward((goal[0], goal[1], path[-1][2]), heading)
            steps += 1
    finally:
        if moving and _mobile(world) and correction == play.pos_corrected:
            world.move_stop()
    return steps


def _cross(world, remaining):
    if not (_storm(world, _boss(world))[0] or _storm_vehicle(world)):
        return {"status": "storm_unobserved"}
    result = {"status": "cross_unconfirmed", "tornado_captures": 0, "steps": 0}
    previous = None
    while remaining() > 0 and _present(world):
        boss = _boss(world)
        storm, end = _storm(world, boss)
        if not storm and boss is not None and not world.play.vehicle:
            return dict(result, status="storm_ended")
        if previous is not None and end is not None and end != previous:
            return dict(result, status="storm_reversed")
        previous = end or previous
        vehicle = _storm_vehicle(world)
        if vehicle is not None:
            if vehicle.entry in STORM_TORNADOES:
                result["tornado_captures"] += 1
            world.play._wait(lambda: not _present(world) or not world.play.vehicle, min(23., remaining()), step=.1)
            if world.play.vehicle:
                return dict(result, status="vehicle_release_unconfirmed", vehicle_entry=vehicle.entry)
            continue
        if end is None or not _mobile(world) or world.play.rooted:
            world.pump(min(.25, remaining()))
            continue
        if math.dist(world.pos, end) <= 7:
            # Winds and old splines can linger while the boss despawns on evade.
            # Allow a delayed object update at the end, but require a live boss.
            if _boss_end(boss) == end and {STORM, STORM_DAMAGE} & _auras(world, boss.guid).keys():
                return dict(result, status="storm_crossed", storm_end="north" if end == _NORTH else "south")
            world.pump(min(.15, remaining()))
            continue
        if not _HALL_MIN <= world.pos[0] <= _HALL_MAX:
            entry = (end[0], world.pos[1], end[2])
            world.play.walk_to(lambda: entry, 1., "tayak", ["cross"], timeout=min(9., remaining()),
                               abort_fn=lambda: not _mobile(world) or _HALL_MIN <= world.pos[0] <= _HALL_MAX,
                               fail="return", require_path=True, allow_ground_links=False)
        else:
            advanced = _walk_hall(world, end, remaining)
            result["steps"] += advanced
            if advanced:
                continue
        world.pump(min(.15, remaining()))
    return result


def execute(world, args, target_field):
    args = list(args)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if (len(args) != 1 or args[0] not in ("status", "spread", "stack", "cross")
            or args[0] == "status" and timeout is not None):
        raise ValueError(_USAGE)
    action = args[0]
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    else:
        if action == "status":
            result = {"status": "inside"}
        elif not _present(world) or action != "cross" and not _mobile(world):
            result = {"status": "character_unavailable"}
        else:
            budget = timeout if timeout is not None else {"spread": 15., "stack": 40., "cross": 90.}[action]
            deadline = time.monotonic() + budget

            def remaining():
                return max(0., deadline - time.monotonic())

            if action == "cross":
                result = _cross(world, remaining)
            elif _storm(world, _boss(world))[0]:
                result = {"status": "storm_active"}
            else:
                result = (_stack if action == "stack" else _spread)(world, remaining)
        if world.map_id == MAP_ID and world.pos is not None:
            result = dict(_status(world, target_field), **result)
    emit_data(world, "tayak_result", dict(result, action=action, map_id=world.map_id))
