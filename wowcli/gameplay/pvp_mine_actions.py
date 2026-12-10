"""Escort moving carts and switch tracks in Silvershard Mines."""

from dataclasses import dataclass
import math
import time

from wowcli.gameplay import pvp_mines, pvp_scoreboard
from wowcli.session import emit_data


DEFAULT_TIMEOUTS = {"pvp-cart": 240, "pvp-switch": 70}
COMMANDS = DEFAULT_TIMEOUTS.keys()
_FOLLOW_RANGE = 13.0
_SWITCH_RANGE = 10.0
_GRAVITY = 19.291105


@dataclass(frozen=True)
class StartingLedge:
    bounds: tuple[float, float, float, float]
    door: tuple[float, float, float]
    approach: tuple[float, float, float]
    edge: tuple[float, float, float]
    landing: tuple[float, float, float]


_STARTING_LEDGES = (
    StartingLedge((819, 876, 112, 172), (830.092, 143.926, 326.5),
                  (823.011, 144.673, 329.006), (821.85, 144.89, 329.006), (816.787, 145.834, 320.616)),
    StartingLedge((605, 663, 194, 254), (652.178, 228.493, 326.917),
                  (659.8, 229.8, 329.006), (661.06, 229.62, 329.006), (665.5, 229.0, 320.473)),
)


def _starting_ledge(position):
    x, y, z = position
    if not 325.5 <= z <= 334:
        return None
    return next((ledge for ledge in _STARTING_LEDGES
                 if ledge.bounds[0] <= x <= ledge.bounds[1] and ledge.bounds[2] <= y <= ledge.bounds[3]), None)


def _leave_platform(world, verb, args, remaining, stopped, go_bytes_field):
    ledge = _starting_ledge(world.pos)
    if ledge is None:
        return None
    play = world.play

    def gate_open():
        return any(obj.kind == "go" and obj.entry == 157819 and obj.position() is not None
                   and math.dist(obj.position(), ledge.door) < 2
                   and obj.u32(go_bytes_field, 1) & 0xFF in (0, 2)
                   for obj in play.objs.values())

    if not play._wait(lambda: stopped() or gate_open(), min(125, remaining())):
        return "starting_gate_unconfirmed"
    if error := stopped():
        return error
    reached = play.walk_to(lambda: ledge.approach, 0.6, verb, args, timeout=remaining(), abort_fn=stopped,
                           fail="return", require_path=True)
    if reached != "ok":
        return stopped() or "platform_exit_unreachable"

    approach = world.pos
    x, y, z = ledge.edge
    lx, ly, lz = ledge.landing
    heading = math.atan2(ly - y, lx - x) % math.tau
    walk_time = math.dist(approach, ledge.edge) / 5.0
    fall_time = math.sqrt(2 * (z - lz) / _GRAVITY)
    if remaining() < walk_time + fall_time:
        return "timed_out"

    world.move_forward(approach, heading, start=True)
    world.pump(walk_time)
    if error := stopped():
        return error
    world.move_forward(ledge.edge, heading)
    speed = math.hypot(lx - x, ly - y) / fall_time
    elapsed = 0.0
    while elapsed < fall_time:
        fraction = elapsed / fall_time
        position = (x + (lx - x) * fraction, y + (ly - y) * fraction, z - 0.5 * _GRAVITY * elapsed ** 2)
        world.move_fall(position, heading, round(elapsed * 1000), speed)
        step = min(0.25, fall_time - elapsed)
        world.pump(step)
        if error := stopped():
            return error
        elapsed += step
    world.move_fall(ledge.landing, heading, round(fall_time * 1000), speed, landed=True)
    world.move_stop()
    world.pump(0.5)
    if error := stopped():
        return error
    if math.dist(world.pos, ledge.landing) > 2.0:
        return "platform_exit_unconfirmed"
    emit_data(world, "pvp_mine_entered", {"map_id": world.map_id, "position": list(world.pos)})
    return None


def _switch(world, name, route, remaining, stopped):
    play = world.play
    switch = pvp_mines.SWITCHES[name]

    def target():
        return next((row for row in pvp_mines.visible_switches(world) if row["switch"] == name), None)

    def confirmed(row):
        return row is not None and row["route"] == route

    row = target()
    if confirmed(row):
        return dict(row, status="already_set")
    if play.walk_to(lambda: switch.approach, 1.5, "pvp-switch", [name, route],
                    timeout=remaining(), abort_fn=stopped, fail="return", require_path=True) != "ok":
        return {"status": stopped() or "switch_unreachable"}

    def ready():
        current = target()
        return confirmed(current) or (current is not None and current["route"] is not None
                                      and not current["switching"] and current["distance"] <= _SWITCH_RANGE)

    play._wait(lambda: stopped() or ready(), min(5, remaining()))
    if error := stopped():
        return {"status": error}
    row = target()
    if confirmed(row):
        return dict(row, status="already_set")
    if not ready():
        return {"status": "switch_unavailable"}
    if not remaining():
        return {"status": "timed_out"}
    world.spellclick(int(row["guid"]))
    play._wait(lambda: stopped() or confirmed(target()), min(6, remaining()))
    after = target()
    if confirmed(after):
        return dict(after, status="switched", previous_route=row["route"])
    return {"status": stopped() or "switch_unconfirmed", "route": after["route"] if after else None}


def _delivery_depot(cart, position):
    for name in pvp_mines.CART_DEPOTS[cart]:
        if math.dist(position[:2], pvp_mines.DEPOTS[name][:2]) <= 8:
            return name
    return None


def _escort(world, cart, remaining, stopped):
    play = world.play
    match = world.pvp_match

    def visible():
        return next((row for row in pvp_mines.visible_carts(play) if row["cart"] == cart), None)

    if visible() is None:
        reached = play.walk_to(lambda: pvp_mines.CART_SPAWNS[cart], _FOLLOW_RANGE, "pvp-cart", [str(cart)],
                               timeout=remaining(), abort_fn=lambda: stopped() or visible() is not None,
                               fail="return", require_path=True)
        if reached == "stuck" and visible() is None:
            return {"status": stopped() or "cart_unreachable"}
        play._wait(lambda: stopped() or visible() is not None, min(8, remaining()))
    if error := stopped():
        return {"status": error}
    first = visible()
    if first is None:
        return {"status": "cart_unavailable"}

    guid = int(first["guid"])
    before = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if before is None:
        return {"status": stopped() or "scoreboard_unconfirmed"}
    baseline = before["objectives"].get("mine_cart_captures")
    if baseline is None:
        return {"status": "scoreboard_unconfirmed"}

    def position():
        obj = play.objs.get(guid)
        return obj.position() if obj is not None else None

    details = {"cart_guid": first["guid"], "team": before["team"]}
    last_depot = None
    next_score_check = 0.0
    while remaining():
        if error := stopped():
            return dict(details, status=error)
        destination = position()
        row = visible()
        if destination is not None and row and row["guid"] == first["guid"]:
            details["owner"] = row["owner"]
            depot = _delivery_depot(cart, destination)
            if (depot and row["owner"] == before["team"]
                    and math.dist(world.pos, destination) < pvp_mines.CONTROL_RADIUS):
                last_depot = depot
        if last_depot and (destination is None or time.monotonic() >= next_score_check):
            score = pvp_scoreboard.refresh_player(world, min(5, remaining()), allow_finished=True)
            captures = score["objectives"].get("mine_cart_captures", 0) if score else 0
            if captures > baseline:
                return dict(details, status="delivered", depot=last_depot, mine_cart_captures=captures)
            next_score_check = time.monotonic() + 1.5
        if destination is None:
            return (dict(details, status="delivery_unconfirmed", depot=last_depot) if last_depot
                    else dict(details, status="cart_lost"))
        if match.scoreboard and match.scoreboard["finished"]:
            return dict(details, status="match_finished")
        if math.dist(world.pos, destination) > _FOLLOW_RANGE:
            start = world.pos
            leg = min(8, remaining())
            reached = play.walk_to(position, 9.0, "pvp-cart", [str(cart)], timeout=leg, stuck_s=leg,
                                   abort_fn=stopped, fail="return", repath=3, require_path=True)
            if reached == "stuck" and math.dist(start, world.pos) < 0.5:
                return dict(details, status="timed_out" if not remaining() else "cart_unreachable")
        else:
            world.pump(min(0.25, remaining()))
    return dict(details, status="timed_out")


def execute(world, verb, args, go_bytes_field):
    count = 1 if verb == "pvp-cart" else 2
    if len(args) not in (count, count + 1) or (len(args) > count and not args[-1].startswith("timeout=")):
        usage = "pvp-cart 1|2|3" if verb == "pvp-cart" else "pvp-switch east|north DEPOT"
        raise ValueError(f"usage: {usage} [timeout=SECONDS]")
    timeout = int(args[-1].partition("=")[2]) if len(args) > count else DEFAULT_TIMEOUTS[verb]
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    if verb == "pvp-cart":
        if args[0] not in ("1", "2", "3"):
            raise ValueError("choose cart 1, 2 or 3")
        cart = int(args[0])
        details = {"cart": cart}
    else:
        name, route = (arg.lower() for arg in args[:2])
        switch = pvp_mines.SWITCHES.get(name)
        if switch is None:
            raise ValueError("choose the east or north switch")
        if route not in (switch.open_route, switch.closed_route):
            raise ValueError(f"available destinations for {name}: {switch.open_route}, {switch.closed_route}")
        details = {"switch": name, "requested_route": route}

    map_id = world.map_id
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def stopped():
        play = world.play
        if (world.map_id != pvp_mines.MAP_ID or world.pos is None or play.is_dead()
                or play.vehicle or play.flight.airborne or world.on_transport):
            return "character_unavailable"
        return None

    if map_id != pvp_mines.MAP_ID:
        result = {"status": "outside_silvershard_mines"}
    elif error := stopped() or _leave_platform(world, verb, args[:count], remaining, stopped, go_bytes_field):
        result = {"status": error}
    elif verb == "pvp-cart":
        result = _escort(world, cart, remaining, stopped)
    else:
        result = _switch(world, name, route, remaining, stopped)
    event = "pvp_mine_cart_result" if verb == "pvp-cart" else "pvp_mine_switch_result"
    emit_data(world, event, {**details, **result, "map_id": map_id})
