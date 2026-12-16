"""Cast a spell during a validated short ground move."""

import math
import time

from wowcli.gameplay import casting, directional_step, foot_path, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 8.0
USAGE = "usage: cast-move SPELL_ID left|right|back|forward YARDS [NAME_OR_GUID|at=X,Y,Z] [preview=1] [timeout=SECONDS]"


def run(world, terrain, spell, target, destination, direction, length, preview, timeout, *, start_after_step=False):
    play, guid, map_id = world.play, world.char_guid, world.map_id
    facing, start, arrival = world.orientation, world.pos, play.teleport_arrival
    result = {"spell_id": spell, "preview": preview, "request_sent": False,
              "target_guid": str(target) if target is not None else None, "at": destination,
              "confirmed_while_moving": False}
    if play.cast_control.active is not None:
        return dict(result, status="cast_in_progress")
    movement, route = directional_step.plan(world, terrain, direction, length)
    result["movement"] = movement
    if route is None:
        return dict(result, status=movement["status"])
    override = spell_override(world, spell)
    effective = override["spell_id"] if override else spell
    cooldown = play.combat.blocking_cooldown(guid, spell_id=effective, catalog=world.client_catalog)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    distances, points, speed = route
    deadline = time.monotonic() + timeout
    execution_position, activity = None, None
    channel_in_motion = False
    casts = world.casts
    previous_channel = play.cast_control.ended_channel

    def same_context():
        return (world.play is play and world.char_guid == guid and world.map_id == map_id
                and play.pending_worldport is None and play.teleport_arrival is arrival)

    with casts.expect(spell=spell) as sequence:
        casts.override = override

        def begin():
            world.cast(spell, target, dest=destination, sequence=sequence)
            result["request_sent"] = True

        def observe(moving):
            nonlocal activity, execution_position, channel_in_motion
            current = play.cast_control.active or play.cast_control.ended_channel
            if current is not None and current is not previous_channel and current.matches(effective, sequence):
                activity = current
                if moving and current.kind == "channel" and current.outcome is None:
                    channel_in_motion |= math.dist(start[:2], world.pos[:2]) > 0.05
            if casts.result is not None:
                if casts.result["status"] == "executed" and moving and execution_position is None:
                    execution_position = world.pos
                if casts.result["status"] != "executed":
                    return "cast_rejected"
            if activity is not None and activity.outcome == "interrupted":
                return "cast_interrupted"
            return None

        motion = foot_path.follow(world, distances, points, direction, facing, speed, start_action=begin,
                                  start_after_step=start_after_step,
                                  stop_reason=lambda: observe(True), timeout=timeout)
        movement.update(motion)

        def finished():
            return not same_context() or observe(False) is not None or casts.result is not None

        if same_context() and result["request_sent"]:
            play._wait(finished, max(0.0, deadline - time.monotonic()), step=0.05)
        reply = casts.result

    if reply is not None:
        result["cast"] = reply
    if not same_context():
        return dict(result, status="context_changed")
    if not result["request_sent"]:
        return dict(result, status=motion["status"])
    if execution_position is not None:
        distance = math.dist(start[:2], execution_position[:2])
        result.update(execution_position=execution_position, moved_before_execution_yards=round(distance, 3),
                      confirmed_while_moving=distance > 0.05)
    if activity is not None and activity.kind == "channel":
        channel = activity.fields()
        if activity.outcome is not None:
            channel["remaining_ms"] = 0
        result["channel"] = dict(channel, status=activity.outcome or "channeling",
                                 observed_while_moving=channel_in_motion)
    if reply is not None:
        return dict(result, status=reply["status"])
    state = "interrupted" if activity is not None and activity.outcome == "interrupted" else "timed_out"
    return dict(result, status=state)


def execute(world, terrain, args, positional, options):
    if (len(positional) not in (3, 4) or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "at"} or options.get("preview", "1") != "1"
            or (len(positional) == 4 and "at" in options)):
        raise ValueError(USAGE)
    spell, direction, length = int(positional[0]), positional[1], float(positional[2])
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if (not 0 < spell <= 0xFFFFFFFF or direction not in directional_step.ANGLES
            or not 0 < length <= directional_step.MAX_YARDS or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(USAGE)
    target = destination = None
    if "at" in options:
        destination = casting.ground_destination(options["at"])
    if len(positional) == 4:
        target = targeting.resolve(world, positional[3])
        if target is None:
            raise ValueError("could not resolve target")
    emit_data(world, "cast_move_result",
              run(world, terrain, spell, target, destination, direction, length, "preview" in options, timeout))
