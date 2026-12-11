"""Leave a live Isle of Conquest gunship and descend with the realm's parachute."""

import math
import struct
import time

from wowcli.gameplay import flight_route, pvp_conquest, transport_deck, transport_ride, transports, vehicles
from wowcli.session import emit_data


# Taxi path and accessible launch points on the 18414 gunship WMOs.
_LAUNCH = {
    195121: (1248, (((-1.0, 24.6, 21.66), math.pi / 2),
                    ((-3.0, 24.6, 21.66), math.pi / 2))),
    195276: (1252, (((7.31, -27.6, 35.0), -math.pi / 2),
                    ((7.31, 27.6, 35.0), math.pi / 2))),
}
_GRAVITY = 19.291105
_JUMP_SPEED = 7.955547
_SLOW_TERMINAL = 7.0
_TERMINAL = 60.148003
_SLOW_FALL = {12438, 66657}
_PARACHUTE = 66657
_PARACHUTE_TRIGGER = 66656
_TICK = 0.125
_GO_BYTES = 0x012


def _body_clear(hit, start, end):
    return all(hit((*start[:2], start[2] + h), (*end[:2], end[2] + h)) is None
               for h in (0.12, 0.85, 1.65))


def _fall_step(position_z, down_speed, seconds, slow):
    limit = _SLOW_TERMINAL if slow else _TERMINAL
    speed = min(limit, down_speed)
    accelerating = min(seconds, (limit - speed) / _GRAVITY)
    drop = speed * accelerating + _GRAVITY * accelerating**2 / 2
    return position_z - drop - limit * (seconds - accelerating), min(limit, speed + _GRAVITY * seconds)


def _arc(hit, start, heading, speed, slow_seconds):
    """Find a release point beyond the hull along a physically clear jump."""
    x, y, z = start
    dx, dy = math.cos(heading) * speed, math.sin(heading) * speed
    points = []
    previous = start
    down_speed = -_JUMP_SPEED
    for index in range(1, 23):
        elapsed = index * _TICK
        z, down_speed = _fall_step(z, down_speed, _TICK, elapsed <= slow_seconds)
        point = (x + dx * elapsed, y + dy * elapsed, z)
        if not _body_clear(hit, previous, point):
            return None
        points.append((elapsed, point, down_speed))
        # Include the lower hull, wings and outriggers in the clearance test.
        if elapsed >= 0.5 and hit((*point[:2], z + 1.65), (*point[:2], z - 65.0)) is None:
            return points
        previous = point
    return None


def _auras(world):
    return {aura["spell_id"]: aura["remaining_ms"]
            for aura in world.play.combat.snapshot(world.char_guid)["auras"]
            if aura["remaining_ms"] != 0}


def _protection_seconds(world):
    auras = _auras(world)
    return max((float("inf") if auras[spell] is None else auras[spell] / 1000
                for spell in _SLOW_FALL if spell in auras), default=0)


def _landing(terrain, collision, point):
    x, y, z = point
    for floor in sorted(terrain.height(pvp_conquest.MAP_ID, x, y, all_levels=True) or (), reverse=True):
        if 5 < z - floor <= 280 and collision.first_hit(pvp_conquest.MAP_ID, point, (x, y, floor + 0.8)) is None:
            return x, y, floor
    return None


def _departure(world, ship, terrain, collision, hit, track, anchors, deadline):
    play = world.play
    map_id = world.map_id
    guid = ship.guid

    def frame(seconds=0):
        state = ship.u32(_GO_BYTES) & 0xFF
        phase = transports.phase_from_fields(ship.transport_phase, state, track.period_ms,
                                              time.monotonic() + seconds)
        if state == 1:
            stops = [timing[0] for timing in track.timing if timing[0] < timing[1]]
            if len(stops) == 1:
                phase = stops[0]
        return track.pose(phase) if phase is not None else None

    def unavailable():
        return (world.map_id != map_id or play.pending_worldport is not None or play.is_dead()
                or play.vehicle or play.rooted
                or (world.pvp_match.scoreboard and world.pvp_match.scoreboard["finished"]))

    def blocked():
        if unavailable():
            return "character_unavailable"
        if not world.on_transport or world.transport_guid != guid:
            return "left_gunship"
        if frame() is None:
            return "gunship_position_unconfirmed"
        if time.monotonic() >= deadline:
            return "timed_out"
        return None

    if error := blocked():
        return {"status": error}
    speed = min(7.0, play.run_speed())
    if speed <= 0:
        return {"status": "movement_locked"}

    start = world.transport_local[:3]
    routes = []
    for anchor, heading in anchors:
        path = transport_deck.supported_path(hit, start, anchor)
        if path is not None:
            launch = (path or (start,))[-1]
            if (_arc(hit, launch, heading, speed, 0.0) is not None
                    and _arc(hit, launch, heading, speed, float("inf")) is not None):
                distance = sum(math.dist(a, b) for a, b in zip((start, *path), path))
                routes.append((distance, path, heading))
    if not routes:
        return {"status": "launch_clearance_unconfirmed"}
    _, path, heading = min(routes, key=lambda route: route[0])
    if error := transport_deck.walk(world, path, frame, blocked, speed_limit=speed):
        return {"status": error}

    launch = world.transport_local[:3]
    waiting = False
    while True:
        if error := blocked():
            return {"status": error}
        if not (_auras(world).keys() & (_SLOW_FALL | {_PARACHUTE_TRIGGER})):
            return {"status": "parachute_unavailable"}
        arc = _arc(hit, launch, heading, speed, _protection_seconds(world))
        if arc is None:
            return {"status": "launch_clearance_unconfirmed"}
        seconds, release, _ = arc[-1]
        estimate, _ = vehicles.passenger_pose(*frame(seconds), (*release, heading))
        ground = _landing(terrain, collision, estimate)
        if ground is not None and deadline - time.monotonic() >= seconds + (estimate[2] - ground[2]) / _SLOW_TERMINAL + 2:
            break
        if not waiting:
            emit_data(world, "pvp_gunship_progress", {"status": "waiting_for_landing", "map_id": map_id})
            waiting = True
        world.pump(0.4)

    def send_deck(point, elapsed, *, jump=False):
        world.transport_local = (*point, heading % math.tau)
        position, direction = vehicles.passenger_pose(*frame(), world.transport_local)
        world.move_fall(position, direction, round(elapsed * 1000), speed, jump=jump,
                        slow=bool(_protection_seconds(world)), vertical_speed=_JUMP_SPEED)

    starting_health = play.me().health
    send_deck(launch, 0, jump=True)
    for elapsed, point, _ in arc:
        world.pump(_TICK)
        if error := blocked():
            return {"status": error}
        send_deck(point, elapsed)

    release_position, direction = world.pos, world.orientation
    actual_ground = _landing(terrain, collision, release_position)
    if actual_ground is not None:
        ground = actual_ground
    transport_ride.observe_self(world, {})
    emit_data(world, "pvp_gunship_progress", {"status": "departed", "map_id": map_id,
                                               "position": release_position, "planned_landing": ground})
    world.move_fall(release_position, direction, round(elapsed * 1000), 0,
                    slow=bool(_protection_seconds(world)), vertical_speed=_JUMP_SPEED)

    descent_z = release_position[2]
    down_speed = arc[-1][2]
    parachute_observed = _PARACHUTE in _auras(world)
    x, y = release_position[:2]
    gx, gy, floor = ground
    for _ in range(400):
        world.pump(_TICK)
        if unavailable():
            return {"status": "character_unavailable"}
        parachute_observed |= _PARACHUTE in _auras(world)
        elapsed += _TICK
        descent_z, down_speed = _fall_step(descent_z, down_speed, _TICK, bool(_protection_seconds(world)))
        if descent_z <= floor:
            world.move_fall(ground, direction, round(elapsed * 1000), 0, landed=True)
            world.move_stop()
            world.pump(0.5)
            if unavailable() or world.on_transport or math.dist(world.pos, ground) > 2.0:
                return {"status": "landing_unconfirmed"}
            return {"status": "landed", "position": world.pos, "parachute_observed": parachute_observed,
                    "health_before_jump": starting_health, "health_after_landing": play.me().health}
        distance = math.hypot(gx - x, gy - y)
        step = min(speed * _TICK, distance)
        if step:
            x += (gx - x) * step / distance
            y += (gy - y) * step / distance
        world.move_fall((x, y, descent_z), direction, round(elapsed * 1000), step / _TICK,
                        slow=bool(_protection_seconds(world)), vertical_speed=_JUMP_SPEED)
    return {"status": "landing_unconfirmed"}


def jump(world, terrain, timeout, display_field, scale_field):
    if world.map_id != pvp_conquest.MAP_ID:
        return {"status": "outside_isle_of_conquest"}
    ship = world.play.objs.get(world.transport_guid)
    if not world.on_transport or world.transport_local is None or ship is None or ship.entry not in _LAUNCH:
        return {"status": "not_aboard_gunship"}
    details = {"gunship_guid": str(ship.guid), "gunship_entry": ship.entry}
    try:
        path, anchors = _LAUNCH[ship.entry]
        track = world.client_catalog.transport_track(path, 20, 10)
        collision = flight_route.model_data(terrain) if terrain is not None else None
        if track is None or collision is None:
            return dict(details, status="gunship_data_unavailable")
        scale = struct.unpack("<f", struct.pack("<I", ship.u32(scale_field)))[0]
        hit = transport_deck.model_ray(collision, ship.u32(display_field), scale)
        result = _departure(world, ship, terrain, collision, hit, track, anchors, time.monotonic() + timeout)
    except flight_route.COLLISION_ERRORS:
        return dict(details, status="gunship_data_unavailable")
    return dict(details, **result)
