"""Wait for current world state and events observed after a command starts."""

import math
import time

from wowcli.session import emit_data


USAGE = "usage: wait-for [group members=N] [map=ID] [evt=KIND[,KIND...]] [timeout=S] [required=1]"


def execute(world, args, positional, options):
    if (positional not in ([], ["group"]) or (positional and "members" not in options)
            or len(args) != len(positional) + len(options)
            or not options.keys() & {"map", "members", "evt"}
            or options.keys() - {"map", "members", "evt", "timeout", "required"}):
        raise ValueError(USAGE)
    map_id = int(options["map"]) if "map" in options else None
    minimum = int(options["members"]) if "members" in options else None
    events = options["evt"].split(",") if "evt" in options else []
    timeout = float(options.get("timeout", 30))
    if ((map_id is not None and not 0 <= map_id <= 0xFFFFFFFF)
            or (minimum is not None and not 1 <= minimum <= 40)
            or not all(events) or not math.isfinite(timeout) or timeout < 0
            or options.get("required", "0") not in ("0", "1")):
        raise ValueError(USAGE)

    matched = None
    cursor = len(world.events)

    def observe(kind):
        nonlocal matched
        if matched is None and kind in events:
            matched = kind

    def ready():
        nonlocal cursor
        # Some script names, e.g. readycheck_done, exist only in the runner
        # history. These records have different lengths and start with a kind.
        if events and matched is None:
            for record in world.events[cursor:]:
                observe(record[0])
            cursor = len(world.events)
        return ((map_id is None or world.map_id == map_id)
                and (minimum is None or len(world.group_members) >= minimum)
                and (not events or matched is not None))

    started = time.monotonic()
    previous = world._wait_event
    if events:
        world._wait_event = observe
    try:
        reached = world.play._wait(ready, timeout, step=0.1)
    finally:
        world._wait_event = previous
    required = options.get("required") == "1"
    result = {"status": "matched" if reached else "timeout", "required": required,
              "elapsed_ms": round((time.monotonic() - started) * 1000), "timeout": timeout,
              "expected": {"map": map_id, "members": minimum, "events": events},
              "map": world.map_id, "members": len(world.group_members), "event": matched}
    emit_data(world, "wait_result", result)
    if not reached and required:
        world.play.stuck("wait-for", args, "condition-timeout")
    return result
