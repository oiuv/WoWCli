"""Walk a fixed target until arrival or a server transfer replaces the move."""

import math


SWIMMING = 0x100000
FLYING = 0x1000000 | 0x800000  # FLYING | CAN_FLY for a controlled vehicle


def execute(world, args, positionals, options, timeout, stuck_s):
    if len(positionals) != 1:
        raise ValueError("usage: goto-path X,Y,Z [map=ID] [range=R] [timeout=S] [stuck=S]")
    goal = tuple(float(v) for v in positionals[0].split(","))
    if len(goal) != 3 or not all(map(math.isfinite, goal)):
        raise ValueError("goto-path requires three finite coordinates X,Y,Z")
    radius = float(options.get("range", 1.5))
    if not math.isfinite(radius) or radius < 0:
        raise ValueError("range must be finite and nonnegative")
    if not all(math.isfinite(t) and t > 0 for t in (timeout, stuck_s)):
        raise ValueError("timeout and stuck must be finite and positive")

    play = world.play
    origin = world.map_id
    if "map" in options and origin != int(options["map"]):
        play.stuck("goto-path", args, "wrong-map have=%s want=%s" % (origin, options["map"]))
    flags = SWIMMING if options.get("swim", "0") not in ("0", "") else 0
    if options.get("fly", "0") not in ("0", ""):
        flags |= FLYING
    previous = play.extra_move_flags
    play.extra_move_flags = flags
    try:
        outcome = play.walk_to(lambda: goal, radius, "goto-path", args, timeout=timeout,
                               stuck_s=stuck_s, stop_on_transfer=True)
    finally:
        play.extra_move_flags = previous

    result = {"from_map_id": origin, "destination": goal, "map_id": world.map_id, "position": world.pos}
    if outcome == "ok":
        play.ok("goto-path", args, "pos=%s" % play.pos_str())
        result["status"] = "arrived"
    elif outcome == "transfer" and play.pending_worldport is not None:
        result.update(status="transfer_pending", target_map_id=play.pending_worldport)
    elif outcome == "transfer":
        result.update(status="teleported", arrival=play.teleport_arrival)
    else:
        result["status"] = "interrupted"
    return result
