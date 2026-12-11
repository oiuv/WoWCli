"""Observe and play the Will of the Emperor encounter."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1008
BOSSES = {"qin": 60399, "jan": 60400}
ADDS = {60396: "rage", 60397: "strength", 60398: "courage", 60480: "spark"}
CONSOLE, MACHINE = 211584, 60648
LIGHTNING, STOMP = 127732, 116969
GROWING_OPPORTUNITY, STRIKE_AURA, STRIKE = 117854, 116808, 116809
MAGNETIZED = {116818: "qin", 117195: "jan"}
GAS = {116803, 118327, 118320}
ARCS = {116968: "left", 116971: "right", 116972: "center"}
_GO_UNUSABLE = 0x04 | 0x10
_IN_COMBAT = 0x00080000
_CONSOLE_RANGE = 3.3
_STOMP_CLEAR = 13.2
_CREDIT_RANGE = 15.5
_ARC_MARGIN = math.radians(60)
_PACKETS = tuple(spell.to_bytes(4, "little") for spell in (LIGHTNING, STOMP))
_USAGE = ("usage: emperor status | start | wait-bosses | dodge [qin|jan] | "
          "combo qin|jan | strike qin|jan [timeout=SECONDS]")


class Observations:
    def __init__(self):
        self.stomps = {}
        self.activation = 0.0

    def watches_spell(self, world, body):
        return world.map_id == MAP_ID and any(pattern in body for pattern in _PACKETS)

    def observe_start(self, world, cast):
        if cast["spell_id"] == STOMP:
            guid = int(cast["caster_guid"])
            boss = world.play.objs.get(guid)
            if boss is not None and boss.entry in BOSSES.values():
                self.stomps[guid] = (time.monotonic(), cast["cast_time_ms"], cast["cast_sequence"])

    def observe_spell(self, world, cast):
        spell = cast["spell_id"]
        guid = int(cast["caster_guid"])
        if spell == STOMP:
            self.stomps.pop(guid, None)
        elif spell == LIGHTNING:
            machine = world.play.objs.get(guid)
            if machine is not None and machine.entry == MACHINE:
                self.activation = time.monotonic()


def _available(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _auras(world, guid):
    return {aura["spell_id"]: (seen, aura) for seen, aura in world.play.combat.auras.get(guid, {}).values()}


def _opportunity(world):
    own = _auras(world, world.char_guid)
    grow = own.get(GROWING_OPPORTUNITY)
    return (grow[1]["stacks_or_charges"] if grow else 0, STRIKE_AURA in own)


def _boss(world, name):
    return world.play.nearest(BOSSES[name], ("unit",), pred=lambda obj: obj.alive() and obj.position() is not None)


def _bosses_ready(world):
    return all((obj := _boss(world, name)) is not None and obj.attackable() for name in BOSSES)


def _adds(world):
    return [obj for entry in ADDS for obj in world.play.objects_of(entry, ("unit",)) if obj.alive()]


def _console(world):
    return world.play.nearest(CONSOLE, ("go",), pred=lambda obj: obj.position() is not None)


def _warning(world, boss):
    now = time.monotonic()
    stomp = world.emperor_observations.stomps.get(boss.guid)
    if stomp is not None:
        seen, cast_time, sequence = stomp
        remaining = seen + cast_time / 1000 - now
        if remaining > 0:
            return {"kind": "stomp", "spell_id": STOMP, "key": (boss.guid, seen, sequence),
                    "remaining": remaining, "origin": boss.position(), "heading": None}
    for spell, (seen, aura) in _auras(world, boss.guid).items():
        if spell not in ARCS:
            continue
        duration = aura["remaining_ms"]
        remaining = seen + (duration if duration is not None else 3000) / 1000 - now
        if remaining > 0:
            heading = boss.spline.heading_at(time.time(), boss.o) if boss.spline is not None else boss.o
            return {"kind": ARCS[spell], "spell_id": spell, "key": (boss.guid, seen, spell),
                    "remaining": remaining, "origin": boss.position(), "heading": heading}
    return None


def _view(obj):
    return {"guid": str(obj.guid), "position": obj.position(), "health": obj.health,
            "attackable": obj.attackable(), "in_combat": bool(obj.unit_flags & _IN_COMBAT)}


def _status(world, flags_field):
    bosses = {}
    for name in BOSSES:
        obj = _boss(world, name)
        if obj is not None:
            warning = _warning(world, obj)
            bosses[name] = dict(_view(obj), warning=_telegraph(warning) if warning else None)
    stacks, strike_ready = _opportunity(world)
    own = _auras(world, world.char_guid)
    console = _console(world)
    return {"bosses": bosses, "growing_opportunity": stacks, "strike_ready": strike_ready,
            "magnetized_by": [name for spell, name in MAGNETIZED.items() if spell in own],
            "titan_gas": not GAS.isdisjoint(own),
            "console": {"guid": str(console.guid), "position": console.position(),
                        "selectable": not bool(console.u32(flags_field) & _GO_UNUSABLE)} if console else None,
            "adds": [dict(_view(obj), name=ADDS[obj.entry]) for obj in _adds(world)]}


def _telegraph(warning):
    return {field: warning[field] for field in ("kind", "spell_id", "origin", "heading")} | {
        "remaining_ms": int(warning["remaining"] * 1000)}


def _start(world, flags_field, remaining):
    if _bosses_ready(world) or _adds(world) or time.monotonic() - world.emperor_observations.activation < 18.0:
        return {"status": "already_active"}
    console = _console(world)
    if console is None:
        return {"status": "console_unavailable"}
    result = {"console_guid": str(console.guid)}

    def point():
        obj = world.play.objs.get(console.guid)
        return obj.position() if obj is not None and not obj.u32(flags_field) & _GO_UNUSABLE else None

    start = point()
    if start is None:
        return dict(result, status="console_unavailable")
    if math.dist(world.pos, start) > _CONSOLE_RANGE:
        world.play.walk_to(point, _CONSOLE_RANGE, "emperor", ["start"], timeout=remaining(),
                           abort_fn=lambda: not _available(world), fail="return", require_path=True)
    if not _available(world):
        return dict(result, status="character_unavailable")
    current = point()
    if current is None:
        return dict(result, status="console_unavailable")
    if math.dist(world.pos, current) > _CONSOLE_RANGE + 0.4:
        return dict(result, status="console_unreachable")
    if not remaining():
        return dict(result, status="timed_out")
    before = world.emperor_observations.activation
    world.gameobject_use(console.guid, report=True)

    def active():
        return world.emperor_observations.activation > before or bool(_adds(world)) or _bosses_ready(world)

    world.play._wait(lambda: not _available(world) or active(), remaining(), step=0.2)
    return dict(result, status="activated" if active() else "activation_unconfirmed")


def _safe(point, warning):
    origin = warning["origin"]
    radius = math.dist(point[:2], origin[:2])
    if warning["kind"] == "stomp":
        return radius >= _STOMP_CLEAR
    if radius >= 26.5:
        return True
    angle = math.atan2(point[1] - origin[1], point[0] - origin[0])
    return radius > 0.5 and abs(math.remainder(angle - warning["heading"], math.tau)) >= _ARC_MARGIN


def _landing(world, warning, other):
    origin = warning["origin"]
    if abs(world.pos[2] - origin[2]) > 3.0:
        return None

    def safe(point):
        return (math.dist(point[:2], origin[:2]) <= _CREDIT_RANGE
                and _safe(point, warning) and (other is None or _safe(point, other)))

    if safe(world.pos):
        return world.pos
    heading = math.atan2(world.pos[1] - origin[1], world.pos[0] - origin[0])
    choices = []
    for i in range(24):
        angle = heading + i * math.tau / 24
        for radius in (9.5, 12.0, 14.5):
            point = (origin[0] + radius * math.cos(angle), origin[1] + radius * math.sin(angle), world.pos[2])
            if safe(point):
                choices.append(point)
    for point in sorted(choices, key=lambda p: math.dist(world.pos, p))[:8]:
        path, _ = world.play.nav_path(world.pos, point, allow_partial=False)
        if path and math.dist(path[-1], point) < 0.8 and safe(path[-1]):
            return path[-1]
    return None


def _dodge(world, name, remaining, previous=None):
    warning = None

    def new_warning():
        nonlocal warning
        boss = _boss(world, name)
        warning = _warning(world, boss) if boss is not None else None
        return warning is not None and warning["key"] != previous

    world.play._wait(lambda: not _available(world) or new_warning(), remaining(), step=0.08)
    if not _available(world):
        return {"status": "character_unavailable"}, previous
    if not new_warning():
        return {"status": "warning_unconfirmed"}, previous
    key = warning["key"]
    other_boss = _boss(world, "jan" if name == "qin" else "qin")
    other = _warning(world, other_boss) if other_boss is not None else None
    result = {"boss": name, "warning": _telegraph(warning), "stacks_before": _opportunity(world)[0],
              "position_before": world.pos}
    point = _landing(world, warning, other)
    if point is None:
        return dict(result, status="safe_position_unavailable"), key
    before, _ = _opportunity(world)
    began = time.monotonic()
    log = world.combat_log
    after = log.sequence

    def improved():
        stacks, ready = _opportunity(world)
        return stacks > before or ready

    def live_warning():
        boss = _boss(world, name)
        current = _warning(world, boss) if boss is not None else None
        return current is not None and current["key"] == key

    movement = "held_position"
    if point != world.pos:
        movement = world.play.walk_to(
            lambda: point, 0.35, "emperor", ["dodge", name], timeout=min(remaining(), warning["remaining"]),
            abort_fn=lambda: not _available(world) or not live_warning(), fail="return",
            require_path=True, allow_ground_links=False,
        )
    wait = max(0.0, warning["remaining"] + 0.6 - (time.monotonic() - began))
    world.play._wait(lambda: not _available(world) or improved(), min(wait, remaining()), step=0.08)
    stacks, ready = _opportunity(world)
    damage = [row for row in log.events if row["sequence"] > after and row["type"] == "damage"
              and row["target_guid"] == str(world.char_guid) and row.get("spell_id") in (STOMP, 116835)]
    return (dict(result, status="opportunity_observed" if improved() else "dodge_unconfirmed",
                 stacks_after=stacks, strike_ready=ready, destination=point, position_after=world.pos,
                 movement=movement, combo_damage=damage), key)


def _strike(world, name, remaining):
    if not _opportunity(world)[1]:
        return {"status": "strike_unavailable"}
    boss = _boss(world, name)
    if boss is None or not boss.attackable():
        return {"status": "boss_unavailable"}
    world.play.face(boss.position())
    budget = remaining()
    if budget <= 0:
        return {"status": "timed_out"}
    cast = world.casts.run(world, STRIKE, boss.guid, min(4.0, budget))
    if cast["status"] != "executed":
        return {"status": cast["status"], "cast": cast}
    hit = str(boss.guid) in cast["hits"]
    return {"status": "strike_landed" if hit else "strike_unconfirmed", "cast": cast, "boss": name}


def _combo(world, name, remaining):
    steps, previous = [], None
    while remaining() > 0 and len(steps) < 10 and not _opportunity(world)[1]:
        result, previous = _dodge(world, name, remaining, previous)
        steps.append(result)
        emit_data(world, "emperor_dodge", result)
        if result["status"] in ("character_unavailable", "warning_unconfirmed"):
            break
    if _opportunity(world)[1]:
        return dict(_strike(world, name, remaining), dodges=steps)
    return {"status": "combo_unconfirmed", "dodges": steps}


def execute(world, arguments, flags_field):
    args = list(arguments)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if not args:
        raise ValueError(_USAGE)
    action = args[0]
    if action in ("combo", "strike", "dodge") and len(args) == 2 and args[1] in BOSSES:
        name = args[1]
    elif len(args) == 1 and action in ("start", "status", "wait-bosses", "dodge"):
        name = None
    else:
        raise ValueError(_USAGE)

    if world.map_id != MAP_ID:
        outcome = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        outcome = {"status": "character_unavailable"}
    else:
        if timeout is None:
            timeout = {"start": 30.0, "wait-bosses": 120.0, "combo": 65.0}.get(action, 18.0)
        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        if action == "status":
            outcome = {"status": "inside"}
        elif action == "wait-bosses":
            world.play._wait(lambda: world.map_id != MAP_ID or _bosses_ready(world), remaining(), step=0.2)
            outcome = {"status": "bosses_ready" if world.map_id == MAP_ID and _bosses_ready(world)
                       else "bosses_unconfirmed"}
        elif not _available(world):
            outcome = {"status": "character_unavailable"}
        elif action == "start":
            outcome = _start(world, flags_field, remaining)
        elif action == "strike":
            outcome = _strike(world, name, remaining)
        elif action == "combo":
            outcome = _combo(world, name, remaining)
        else:
            if name is None:
                visible = {key: obj for key in BOSSES if (obj := _boss(world, key)) is not None and obj.attackable()}
                name = min(visible, key=lambda key: math.dist(world.pos, visible[key].position())) if visible else None
            outcome = _dodge(world, name, remaining)[0] if name is not None else {"status": "boss_unavailable"}
        if world.map_id == MAP_ID and world.pos is not None:
            outcome = dict(_status(world, flags_field), **outcome)
    emit_data(world, "emperor_result", dict(outcome, action=action, map_id=world.map_id))
