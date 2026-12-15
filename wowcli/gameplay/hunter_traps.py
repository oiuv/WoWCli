"""Place and observe the hunter's native traps in build 18414."""

from dataclasses import dataclass
import math
from time import monotonic

from wowcli.gameplay import aura_cancel, auras, targeting
from wowcli.gameplay.casting import ground_destination
from wowcli.session import emit_data


@dataclass(frozen=True)
class Trap:
    spell: int
    launched_spell: int
    entry: int
    effects: tuple[int, ...]


TRAPS = {
    "freezing": Trap(1499, 60192, 2561, (3355,)),
    "ice": Trap(13809, 82941, 164639, (135299,)),
    "explosive": Trap(13813, 82939, 164839, (13812, 149575)),
    "snake": Trap(34600, 82948, 183957, (57879,)),
}
LAUNCHER = 77769
LAUNCH_RANGE = 40.0
SNAKES = (19833, 19921)
USAGE = ("usage: hunter-traps [launcher on|off [preview=1] | "
         "place freezing|ice|explosive|snake [at=X,Y,Z|on=TARGET] [preview=1] [timeout=SECONDS] | "
         "effects freezing|ice|explosive|snake TARGET [wait=SECONDS]]")


def _launcher_aura(world):
    return auras.observed_aura(world.play.combat.auras.get(world.char_guid, {}), LAUNCHER, world.char_guid)


def _owned_traps(world, owner_field, trap):
    return {obj.guid: obj for obj in world.play.objects_of(trap.entry, ("go",))
            if obj.u64(owner_field) == world.char_guid and obj.position() is not None}


def _describe(obj):
    return {"guid": str(obj.guid), "entry": obj.entry, "position": obj.position(), "state": obj.go_state}


def _status(world, owner_field):
    player = world.play
    return {"status": "observed", "launcher_active": _launcher_aura(world) is not None,
            "traps": [{"trap": key, "spell_id": trap.spell,
                       "known": trap.spell in player.known_spells if player.spellbook_seen else None,
                       "objects": [_describe(obj) for obj in _owned_traps(world, owner_field, trap).values()]}
                      for key, trap in TRAPS.items()]}


def _unavailable(world):
    player = world.play
    return (player.me() is None or player.is_dead() or player.on_taxi()
            or player.pending_worldport is not None or world.pos is None)


def _launcher(world, writer, turn_on, preview):
    player, caster, map_id = world.play, world.char_guid, world.map_id
    active = _launcher_aura(world) is not None
    result = {"action": "launcher", "requested_active": turn_on, "launcher_active": active,
              "preview": preview, "request_sent": False}
    if _unavailable(world):
        return dict(result, status="unavailable")
    if active == turn_on:
        return dict(result, status="already_set")
    if turn_on and LAUNCHER not in player.known_spells:
        return dict(result, status="spell_not_learned" if player.spellbook_seen else "spellbook_unavailable")
    if preview:
        return dict(result, status="ready")

    def same_session():
        return world.play is player and world.char_guid == caster and world.map_id == map_id

    if turn_on:
        deadline = monotonic() + 6.0
        cast = world.casts.run(world, LAUNCHER, None, 6.0, check_cooldown=True)
        result.update(cast=cast, request_sent=cast["status"] != "cooldown")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])
        player._wait(lambda: not same_session() or _launcher_aura(world) is not None,
                     max(0.0, deadline - monotonic()))
    else:
        packet = aura_cancel.encode_request(writer, caster, LAUNCHER)
        cancellation = aura_cancel.cancel(world, caster, str(LAUNCHER),
                                         lambda _: world.send_packet(aura_cancel.CANCEL_AURA, packet), same_session)
        result.update(cancellation=cancellation, request_sent=cancellation["request_sent"])
    if not same_session():
        return dict(result, status="session_changed")
    active = _launcher_aura(world) is not None
    return dict(result, launcher_active=active, status="set" if active == turn_on else "unconfirmed")


def _place(world, owner_field, key, options, timeout):
    player, caster, map_id = world.play, world.char_guid, world.map_id
    trap = TRAPS[key]
    launched = _launcher_aura(world) is not None
    result = {"action": "place", "trap": key, "spell_id": trap.spell, "launcher_active": launched,
              "preview": "preview" in options, "request_sent": False}
    if _unavailable(world):
        return dict(result, status="unavailable")
    if trap.spell not in player.known_spells:
        return dict(result, status="spell_not_learned" if player.spellbook_seen else "spellbook_unavailable")
    if not launched and options.keys() & {"at", "on"}:
        return dict(result, status="launcher_required")
    if "on" in options:
        unit = targeting.visible_unit(world, options["on"])
        point = unit.position()
        result["destination_target_guid"] = str(unit.guid)
        if point is None:
            return dict(result, status="position_unavailable")
    else:
        point = ground_destination(options["at"]) if "at" in options else world.pos
    distance = math.dist(world.pos, point)
    result.update(destination=point, distance_yards=round(distance, 2),
                  effective_spell_id=trap.launched_spell if launched else trap.spell)
    if launched and distance > LAUNCH_RANGE:
        return dict(result, status="out_of_range")
    effective = result["effective_spell_id"]
    cooldown = player.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                               include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if result["preview"]:
        return dict(result, status="ready")

    def same_session():
        return world.play is player and world.char_guid == caster and world.map_id == map_id

    previous = _owned_traps(world, owner_field, trap)
    deadline = monotonic() + timeout
    fallback = {"spell_id": trap.launched_spell, "override_aura_id": LAUNCHER} if launched else None
    cast = world.casts.run(world, trap.spell, None, timeout, destination=point if launched else None,
                           check_cooldown=True, fallback_override=fallback)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    placement = None

    def visible():
        nonlocal placement
        if not same_session():
            return True
        fresh = [obj for guid, obj in _owned_traps(world, owner_field, trap).items() if guid not in previous]
        if fresh:
            placement = min(fresh, key=lambda obj: math.dist(point, obj.position()))
        return placement is not None

    player._wait(visible, max(0.0, deadline - monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if placement is None:
        return dict(result, status="placement_unconfirmed")
    placement_offset = math.dist(point, placement.position())
    return dict(result, status="placed" if placement_offset <= (2.0 if launched else 4.0) else "placement_mismatch",
                placement=_describe(placement), placement_offset_yards=round(placement_offset, 2))


def _effects(world, unit_owner_fields, key, token, wait):
    player, caster, map_id = world.play, world.char_guid, world.map_id
    unit = targeting.visible_unit(world, token)
    trap = TRAPS[key]
    guid = unit.guid

    def sources():
        return {str(caster), *(str(obj.guid) for obj in player.objs.values() if obj.kind == "unit"
                               and any(obj.u64(field) == caster for field in unit_owner_fields))}

    def state():
        owned = sources()
        active = [(slot, stamp, aura) for slot, (stamp, aura) in player.combat.auras.get(guid, {}).items()
                  if aura["spell_id"] in trap.effects and (aura["caster_guid"] in owned
                     or (key == "ice" and aura["caster_guid"] == str(guid)))]
        snakes = [] if key != "snake" else [obj for entry in SNAKES for obj in player.objects_of(entry, ("unit",))
                                             if str(obj.guid) in owned]
        return active, snakes

    baseline, old_snakes = state()
    start = world.combat_log.sequence if wait is not None else 0
    active, snakes, events = [], [], []

    def observed():
        nonlocal active, snakes, events
        if world.play is not player or world.char_guid != caster or world.map_id != map_id:
            return True
        if player.objs.get(guid) is not unit:
            return True
        active, snakes = state()
        owned = sources()
        events = [row for row in world.combat_log.events if row["sequence"] > start
                  and row["type"] in ("damage", "miss") and row["target_guid"] == str(guid)
                  and row.get("spell_id") in trap.effects and row["source_guid"] in owned]
        return bool(events) or any(aura not in baseline for aura in active) or any(obj not in old_snakes for obj in snakes)

    timed_out = not player._wait(observed, wait, step=0.05) if wait is not None else False
    if world.play is not player or world.char_guid != caster or world.map_id != map_id:
        status = "session_changed"
    elif player.objs.get(guid) is not unit:
        status = "target_left_view"
    else:
        if wait is None:
            observed()
        status = "timed_out" if timed_out else "observed"
    return {"action": "effects", "trap": key, "status": status, "target_guid": str(guid),
            "auras": [dict(auras.reported_aura(row), owner_verified=row[2]["caster_guid"] != str(guid))
                      for row in active], "events": events[-20:],
            "snakes": [{"guid": str(obj.guid), "entry": obj.entry, "position": obj.position()} for obj in snakes]}


def execute(world, writer, owner_field, unit_owner_fields, args, positional, options):
    if not args:
        result = _status(world, owner_field)
    elif len(args) != len(positional) + len(options) or not positional or options.get("preview", "1") != "1":
        raise ValueError(USAGE)
    elif positional[0] == "launcher" and positional[1:] in (["on"], ["off"]) and options.keys() <= {"preview"}:
        result = _launcher(world, writer, positional[1] == "on", "preview" in options)
    elif (positional[0] == "place" and len(positional) == 2 and positional[1] in TRAPS
          and options.keys() <= {"at", "on", "preview", "timeout"} and not {"at", "on"} <= options.keys()):
        timeout = float(options.get("timeout", 7))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        result = _place(world, owner_field, positional[1], options, timeout)
    elif (positional[0] == "effects" and len(positional) == 3 and positional[1] in TRAPS
          and options.keys() <= {"wait"}):
        wait = float(options["wait"]) if "wait" in options else None
        if wait is not None and (not math.isfinite(wait) or wait <= 0):
            raise ValueError("wait must be finite and positive")
        result = _effects(world, unit_owner_fields, positional[1], positional[2], wait)
    else:
        raise ValueError(USAGE)
    emit_data(world, "hunter_traps", result)
