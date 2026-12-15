"""Step off a checked ledge and report the observed landing and fall damage."""

from dataclasses import dataclass
import math

from navpath import water
from wowcli.gameplay import directional_step, flight_route, foot_path, jumping, knockback, movement_effects
from wowcli.session import emit_data


DEFAULT_EDGE = 8.0
DEFAULT_DROP = 14.0
WALK_SAMPLE = 0.25
STEP_HEIGHT = 0.9
MAX_AIR_SECONDS = 10.0
NORMAL_TERMINAL = 60.148003
SLOW_TERMINAL = 7.0
USAGE = "usage: drop [edge=YARDS] [max-drop=YARDS] [preview=1]"


@dataclass(frozen=True)
class Fall:
    horizontal: float
    downward: float
    facing: float
    slow: bool

    def velocity(self, elapsed):
        terminal = SLOW_TERMINAL if self.slow else NORMAL_TERMINAL
        return min(terminal, self.downward + knockback.GRAVITY * elapsed)

    def position(self, origin, elapsed):
        speed = self.velocity(0)
        accelerated = (self.velocity(elapsed) - speed) / knockback.GRAVITY
        height = (speed + 0.5 * knockback.GRAVITY * accelerated) * accelerated
        height += self.velocity(elapsed) * (elapsed - accelerated)
        distance = self.horizontal * elapsed
        x, y, z = origin
        return x + distance * math.cos(self.facing), y + distance * math.sin(self.facing), z - height


def _floor(data, collision, map_id, x, y, z):
    above, below = z + STEP_HEIGHT, z - STEP_HEIGHT
    hit = collision.first_hit(map_id, (x, y, above), (x, y, below))
    ground = water.ground_at(data, map_id, x, y)
    levels = [value for value in (ground, hit.point[2] if hit else None)
              if value is not None and below <= value <= above]
    return max(levels, default=None)


def _approach(terrain, data, collision, map_id, origin, heading, limit):
    if not jumping._walkable(terrain, map_id, origin) or not jumping._supported(data, collision, map_id, origin):
        return "ground_unknown", None
    dx, dy = math.cos(heading), math.sin(heading)
    x, y, _ = origin
    distances, points = [0.0], [origin]

    def sample(distance, base_z):
        px, py = x + dx * distance, y + dy * distance
        pz = _floor(data, collision, map_id, px, py, base_z)
        return (px, py, pz) if pz is not None else None

    for step in range(1, math.ceil(limit / WALK_SAMPLE) + 1):
        distance = min(limit, step * WALK_SAMPLE)
        point = sample(distance, points[-1][2])
        if point is not None:
            distances.append(distance)
            points.append(point)
            continue

        # Locate the transition without sending a ground packet over the drop.
        left, right = distances[-1], distance
        base = points[-1][2]
        landing_edge = points[-1]
        for _ in range(5):
            middle = (left + right) / 2
            point = sample(middle, base)
            if point is None:
                right = middle
            else:
                left, landing_edge = middle, point
        if left > distances[-1]:
            distances.append(left)
            points.append(landing_edge)
        launch = (x + dx * right, y + dy * right, landing_edge[2])
        if reason := directional_step._clear(terrain, map_id, [*points, launch], heading):
            return reason, None
        return "ready", (distances, points, launch)
    return "no_ledge", None


def _air(terrain, data, collision, map_id, origin, fall, max_drop, *,
         minimum_drop=STEP_HEIGHT, time_limit=MAX_AIR_SECONDS):
    target = knockback.landing(collision, map_id, origin, fall, data, time_limit=time_limit)
    if target is None:
        return "landing_unknown", None
    duration, destination = target
    height = origin[2] - destination[2]
    if height < minimum_drop or not jumping._walkable(terrain, map_id, destination):
        return "landing_unwalkable", None
    if height > max_drop:
        return "drop_too_high", (duration, destination, None)
    samples = jumping.trace_arc(collision, map_id, origin, destination, fall.facing, duration,
                                lambda elapsed: fall.position(origin, elapsed))
    if samples is None:
        return "obstacle", None
    return "ready", (duration, destination, samples)


def _slow_fall(play):
    return bool(play.movement_effects.flags & movement_effects.SLOW_FALL)


def _run(world, terrain, edge, max_drop, preview):
    play, map_id, heading, origin = world.play, world.map_id, world.orientation, world.pos
    result = {"map_id": map_id, "start": origin, "orientation": heading, "preview": preview,
              "movement_sent": False, "landing_packet_sent": False, "max_drop_yards": max_drop}
    if reason := foot_path.blocked(world):
        return dict(result, status=reason)
    if terrain is None or not (data := terrain.default_data_dir()):
        return dict(result, status="navigation_unavailable")
    if play.run_speed() <= 0:
        return dict(result, status="cannot_move")
    try:
        collision = flight_route.model_data(terrain)
        if collision is None:
            return dict(result, status="collision_unavailable")
        status, approach = _approach(terrain, data, collision, map_id, origin, heading, edge)
        if approach is None:
            return dict(result, status=status)
        distances, points, launch = approach
        fall = Fall(play.run_speed(), 0.0, heading, _slow_fall(play))
        status, path = _air(terrain, data, collision, map_id, launch, fall, max_drop)
    except terrain.NavError:
        return dict(result, status="navigation_unavailable")
    except flight_route.COLLISION_ERRORS:
        return dict(result, status="collision_unavailable")

    result.update(edge=launch, approach_yards=round(distances[-1], 2), slow_fall=fall.slow)
    if path is not None:
        duration, destination, samples = path
        result.update(expected_landing=destination, fall_ms=round(duration * 1000),
                      drop_yards=round(launch[2] - destination[2], 2))
    if status != "ready" or preview:
        return dict(result, status=status)

    guid, correction, arrival = world.char_guid, play.pos_corrected, play.teleport_arrival

    def same_position_context():
        return (world.play is play and world.char_guid == guid and world.map_id == map_id
                and play.pos_corrected == correction and play.teleport_arrival is arrival
                and play.pending_worldport is None)

    if distances[-1] > 0.0:
        result["movement_sent"] = True
        motion = foot_path.follow(world, distances, points, "forward", heading, play.run_speed, stop_at_end=False)
        if motion["status"] != "moved":
            return dict(result, status="interrupted", position=world.pos)
    elif same_position_context():
        world.move_forward(origin, heading, start=True)
        result["movement_sent"] = True
    if not same_position_context() or foot_path.blocked(world):
        return dict(result, status="interrupted", position=world.pos)

    # The ledge walk uses live running speed. Recheck the launch if a snare
    # or a feather-fall update arrived on the approach.
    live = Fall(play.run_speed(), 0.0, heading, _slow_fall(play))
    if live != fall:
        status, path = _air(terrain, data, collision, map_id, launch, live, max_drop)
        if status != "ready" or live.horizontal <= 0:
            world.move_stop()
            return dict(result, status=status if live.horizontal > 0 else "cannot_move", position=world.pos)
        fall = live
        duration, destination, samples = path
        result.update(expected_landing=destination, fall_ms=round(duration * 1000),
                      drop_yards=round(launch[2] - destination[2], 2), slow_fall=fall.slow)

    health_before, checkpoint = play.me().health, world.combat_log.sequence
    world.move_fall(launch, heading, 0, fall.horizontal, slow=fall.slow)
    previous, total = 0.0, 0.0
    while True:
        for elapsed, point in samples:
            world.pump(elapsed - previous)
            if not same_position_context() or play.is_dead() or play.knockback.active:
                return dict(result, status="interrupted", position=world.pos)
            if fall.slow != _slow_fall(play):
                # Change the simulated fall at the last position we sent.
                fall = Fall(fall.horizontal, fall.velocity(previous), heading, _slow_fall(play))
                total += previous
                try:
                    status, path = _air(terrain, data, collision, map_id, world.pos, fall, math.inf,
                                        minimum_drop=0.0, time_limit=MAX_AIR_SECONDS - total)
                    if status != "ready":
                        fall = Fall(0.0, fall.downward, heading, fall.slow)
                        status, path = _air(terrain, data, collision, map_id, world.pos, fall, math.inf,
                                            minimum_drop=0.0, time_limit=MAX_AIR_SECONDS - total)
                except (terrain.NavError, *flight_route.COLLISION_ERRORS):
                    status = "landing_unknown"
                if status != "ready":
                    return dict(result, status="landing_unknown", position=world.pos)
                result["fall_replanned"] = True
                duration, destination, samples = path
                previous = 0.0
                break
            landed = elapsed == duration
            world.move_fall(point, heading, round((total + elapsed) * 1000), fall.horizontal,
                            landed=landed, slow=fall.slow, vertical_speed=fall.downward)
            previous = elapsed
        else:
            break

    result["landing_packet_sent"] = True
    if same_position_context():
        world.move_stop()
    world.pump(0.35)
    if not same_position_context():
        return dict(result, status="position_changed", position=world.pos)
    damage = [row for row in world.environment.damage if row["sequence"] > checkpoint
              and row["map_id"] == map_id and row["cause"] == "fall"]
    unit = play.me()
    return dict(result, status="landed", position=world.pos, actual_fall_ms=round((total + duration) * 1000),
                health_before=health_before, health_after=unit.health if unit else None,
                fall_damage=damage)


def execute(world, terrain, args, positional, options):
    if (positional or len(args) != len(options) or options.keys() - {"edge", "max-drop", "preview"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    edge, max_drop = float(options.get("edge", DEFAULT_EDGE)), float(options.get("max-drop", DEFAULT_DROP))
    if not 0 < edge <= directional_step.MAX_YARDS or not math.isfinite(max_drop) or max_drop <= 0:
        raise ValueError(USAGE)
    emit_data(world, "drop_result", _run(world, terrain, edge, max_drop, "preview" in options))
