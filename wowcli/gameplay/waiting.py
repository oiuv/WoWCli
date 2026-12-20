"""Wait for current world state and events observed after a command starts."""

from contextlib import contextmanager
import json
import math
import re
import time

from wowcli.session import emit_data, event_fields


USAGE = "usage: wait-for [group members=N] [map=ID] [evt=KIND[,KIND...]] [timeout=S] [required=1]"
EXPECT_USAGE = "usage: expect-event KIND [match=FIELD=VALUE ...] [timeout=S] -- COMMAND ..."
EVENT_NAME = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
FIELD_PATH = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*(?:\.(?:[a-zA-Z_][a-zA-Z0-9_]*|0|[1-9][0-9]{0,9}))*")


@contextmanager
def _observe_events(world, callback):
    previous = world._wait_event

    def observe(kind, fields):
        if previous is not None:
            previous(kind, fields)
        callback(kind, fields)

    world._wait_event = observe
    try:
        yield
    finally:
        world._wait_event = previous


def expect_arguments(args):
    if "--" not in args:
        raise ValueError(EXPECT_USAGE)
    delimiter = args.index("--")
    if delimiter < 1 or delimiter == len(args) - 1 or not EVENT_NAME.fullmatch(args[0]):
        raise ValueError(EXPECT_USAGE)
    matches = {}
    timeout = None
    for token in args[1:delimiter]:
        key, _, value = token.partition("=")
        if key == "timeout" and timeout is None:
            timeout = float(value)
            if not math.isfinite(timeout) or timeout < 0:
                raise ValueError("expect-event timeout must be finite and nonnegative")
        elif key == "match":
            field, separator, literal = value.partition("=")
            if not separator or not literal or not FIELD_PATH.fullmatch(field) or field in matches:
                raise ValueError(EXPECT_USAGE)
            try:
                expected = json.loads(literal)
            except json.JSONDecodeError:
                expected = literal
            if isinstance(expected, (dict, list)) or (isinstance(expected, float) and not math.isfinite(expected)):
                raise ValueError("expect-event match values must be JSON scalars or plain words")
            matches[field] = expected
        else:
            raise ValueError(EXPECT_USAGE)
    return args[0], matches, 3.0 if timeout is None else timeout, " ".join(args[delimiter + 1:])


def expect(world, args, dispatch):
    event, matches, timeout, command = expect_arguments(args)
    matched = False
    observed = None
    missing = []
    started = time.monotonic()

    def observe(kind, fields):
        nonlocal matched, observed, missing
        if kind != event or matched:
            return
        payload = event_fields(fields)
        observed = {}
        for path in matches:
            value = payload
            for part in path.split("."):
                if isinstance(value, dict) and part in value:
                    value = value[part]
                elif isinstance(value, list) and part.isdecimal() and int(part) < len(value):
                    value = value[int(part)]
                else:
                    break
            else:
                observed[path] = value
        missing = [path for path in matches if path not in observed]
        matched = not missing and all(type(observed[path]) is type(value) and observed[path] == value
                                      for path, value in matches.items())

    with _observe_events(world, observe):
        dispatch(command)
        if not matched and timeout:
            world.play._wait(lambda: matched, timeout, step=0.1)

    status = "matched" if matched else ("mismatch" if observed is not None else "timeout")
    result = {"status": status, "event": event, "matches": matches,
              "observed": observed, "missing": missing, "timeout": timeout,
              "elapsed_ms": round((time.monotonic() - started) * 1000)}
    emit_data(world, "expect_event_result", result)
    if not matched:
        world.play.stuck("expect-event", args, "event-" + status)
    return result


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

    def observe(kind, fields=None):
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
    if events:
        with _observe_events(world, observe):
            reached = world.play._wait(ready, timeout, step=0.1)
    else:
        reached = world.play._wait(ready, timeout, step=0.1)
    required = options.get("required") == "1"
    result = {"status": "matched" if reached else "timeout", "required": required,
              "elapsed_ms": round((time.monotonic() - started) * 1000), "timeout": timeout,
              "expected": {"map": map_id, "members": minimum, "events": events},
              "map": world.map_id, "members": len(world.group_members), "event": matched}
    emit_data(world, "wait_result", result)
    if not reached and required:
        world.play.stuck("wait-for", args, "condition-timeout")
    return result
