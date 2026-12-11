"""Argent Tournament training mounts, mounted actions, and quest credit."""

import math
import time

from wowcli.factions import FACTION_BY_RACE
from wowcli.gameplay import inventory, joust_duel, vehicles
from wowcli.session import emit_data


MAP_ID = 571
DEFAULT_TIMEOUT = 40
_MOUNTS = {"alliance": (33843, 33845), "horde": (33842, 33844)}
_DUMMIES = {"melee": 33229, "ranged": 33243, "charge": 33272}
_QUESTS = {"melee": (13828, 13829, 5), "ranged": (13835, 13838, 2), "charge": (13837, 13839, 2)}
_SPELLS = {"thrust": 62544, "shield-breaker": 62575, "charge": 62960, "defend": 62552}
_DEFAULT_TARGET = {"thrust": "melee", "shield-breaker": "ranged", "charge": "charge"}
_SHIELDS = {62552, 62719, 64100, 66482}
_SHIELD_VISUALS = {63130: 1, 63131: 2, 63132: 3}
_SHARED_MOUNT_RECOVERY = 1.5
_LANCES = {46069, 46070, 46106}
_RACKS = {194618, 194622}
_SPELLCLICK = 0x01000000
_NOT_SELECTABLE = 0x02000000


def _nearby(world, entry):
    if world.pos is None or entry is None:
        return []
    units = [unit for unit in world.play.objects_of(entry, ("unit",)) if unit.alive()]
    return sorted(units, key=lambda unit: (math.dist(world.pos, unit.position()), unit.guid))


def _shields(play, guid):
    auras = play.combat.auras.get(guid, {})
    layers = [max(1, aura["stacks_or_charges"]) for _, aura in auras.values()
              if aura["spell_id"] in _SHIELDS]
    if layers:
        return max(layers)
    return max((_SHIELD_VISUALS.get(aura["spell_id"], 0) for _, aura in auras.values()), default=0)


def _progress(play, target):
    log = play.quest_log()
    alliance, horde, required = _QUESTS[target]
    return [{"quest_id": quest, "count": log[quest]["counts"][1], "required": required,
             "quest_status": play.quest_status(quest)}
            for quest in (alliance, horde) if quest in log]


def _equipped(world, inventory_field):
    play = world.play
    weapon = play.objs.get(inventory.equipment_slots(play, inventory_field).get(15))
    return weapon is not None and weapon.entry in _LANCES


def _clickable(unit):
    return unit.alive() and bool(unit.npc_flags & _SPELLCLICK) and not unit.unit_flags & _NOT_SELECTABLE


def _describe(world, unit):
    point = unit.position()
    return {"guid": str(unit.guid), "entry": unit.entry, "position": point,
            "distance": round(math.dist(world.pos, point), 2)}


def _status(world, entry, inventory_field):
    play = world.play
    return {"status": "inside", "lance_equipped": _equipped(world, inventory_field),
            "vehicle": vehicles.snapshot(world),
            "duel": world.joust_duel.snapshot(world), "rivals": joust_duel.rivals(world, _shields),
            "mounts": [dict(_describe(world, unit), clickable=_clickable(unit)) for unit in _nearby(world, entry)],
            "targets": [dict(_describe(world, unit), target=kind, shields=_shields(play, unit.guid))
                        for kind, entry in _DUMMIES.items() for unit in _nearby(world, entry)],
            "training": {kind: _progress(play, kind) for kind in _DUMMIES}}


def _lance(world, remaining, inventory_field):
    play = world.play
    if _equipped(world, inventory_field):
        return {"status": "already_equipped"}
    if carried := _LANCES.intersection(inventory.carried_counts(play)):
        return {"status": "already_carried", "item_id": min(carried)}

    def blocked():
        return (world.map_id != MAP_ID or world.pos is None or play.is_dead() or play.vehicle
                or play.controlled_guid() or play.flight.airborne or play.on_taxi())

    if blocked():
        return {"status": "character_unavailable"}
    racks = [obj for entry in _RACKS for obj in play.objects_of(entry, ("go",))]
    rack = min(racks, key=lambda obj: math.dist(world.pos, obj.position()), default=None)
    if rack is None:
        return {"status": "rack_unavailable"}

    def position():
        obj = play.objs.get(rack.guid)
        return obj.position() if obj is not None else None

    if math.dist(world.pos, rack.position()) > 4:
        reached = play.walk_to(position, 4, "joust", ["lance"], timeout=remaining(),
                               abort_fn=blocked, fail="return", require_path=True)
        if reached != "ok":
            return {"status": "rack_unreachable" if remaining() else "timed_out"}
    point = position()
    if blocked() or point is None or math.dist(world.pos, point) > 4.5:
        return {"status": "rack_unavailable"}
    if not remaining():
        return {"status": "timed_out"}

    world.gameobject_use(rack.guid)
    play._wait(lambda: blocked() or _LANCES.intersection(inventory.carried_counts(play)), min(6, remaining()))
    carried = _LANCES.intersection(inventory.carried_counts(play))
    return {"status": "acquired" if carried else "acquisition_unconfirmed",
            "item_id": min(carried) if carried else None, "rack_guid": str(rack.guid)}


def _mount(world, entry, ridden_entry, requested, remaining, inventory_field):
    play = world.play
    if not _equipped(world, inventory_field):
        return {"status": "lance_required"}
    if world.pos is None or play.is_dead() or play.vehicle or play.controlled_guid() or play.flight.airborne or play.on_taxi():
        return {"status": "character_unavailable"}
    unit = next((obj for obj in _nearby(world, entry) if _clickable(obj)
                 and (requested is None or obj.guid == requested)), None)
    if unit is None:
        return {"status": "mount_unavailable"}

    def position():
        current = play.objs.get(unit.guid)
        return current.position() if current is not None and _clickable(current) else None

    def blocked():
        return world.map_id != MAP_ID or play.is_dead() or play.vehicle

    if math.dist(world.pos, unit.position()) > 4:
        result = play.walk_to(position, 4, "joust", ["mount", str(unit.guid)], timeout=remaining(),
                              abort_fn=blocked, fail="return", require_path=True)
        if result != "ok":
            return {"status": "mount_unreachable" if remaining() else "timed_out"}
    point = position()
    if blocked() or point is None or math.dist(world.pos, point) > 4.5:
        return {"status": "mount_unavailable"}
    if not remaining():
        return {"status": "timed_out"}

    def seated():
        bar = play.control_bar
        guid = play.vehicle_guid
        mount = play.objs.get(guid)
        return (mount is not None and mount.entry == ridden_entry and play.vehicle_control_guid == guid
                and play.vehicle_seat is not None and bar is not None and bar.owner == guid)

    world.spellclick(unit.guid)
    play._wait(lambda: seated() or world.map_id != MAP_ID or play.is_dead(), min(8, remaining()))
    return {"status": "mounted" if seated() else "mount_unconfirmed",
            "stabled_mount_guid": str(unit.guid), "vehicle": vehicles.snapshot(world)}


def _strike(world, entry, verb, kind, remaining):
    play = world.play
    state = vehicles.snapshot(world)
    dueling = kind == "duel"
    if state["status"] != "driver" or (state["entry"] != entry and
            not ((dueling or verb == "defend") and joust_duel.tournament_driver(world))):
        return {"status": "not_on_tournament_mount" if dueling else "not_on_training_mount"}
    vehicle = int(state["vehicle_guid"])
    action = next((button for button in state["actions"] if button["spell_id"] == _SPELLS[verb]), None)
    if action is None:
        return {"status": "action_unavailable"}
    if dueling:
        target = world.joust_duel.target(world)
        if target is None:
            return {"status": "no_active_duel", "duel": world.joust_duel.snapshot(world)}
    else:
        target = next(iter(_nearby(world, _DUMMIES[kind])), None) if kind else play.objs.get(vehicle)
    if target is None or target.position() is None:
        return {"status": "target_unavailable"}

    def blocked():
        return (world.map_id != MAP_ID or play.is_dead() or play.vehicle_control_guid != vehicle
                or dueling and world.joust_duel.target(world) is None)

    attack_range = 4 if verb == "thrust" else 18
    if kind and math.dist(world.pos, target.position()) > attack_range:
        result = play.walk_to(target.position, attack_range, "joust", ["strike", verb], timeout=remaining(),
                              abort_fn=blocked, fail="return", require_path=True)
        if result != "ok":
            return {"status": "target_unreachable" if remaining() else "timed_out"}
    point = target.position()
    if point is None or blocked() or target.guid not in play.objs:
        return {"status": "target_unavailable"}
    if kind and verb != "thrust" and math.dist(world.pos, point) < 5:
        return {"status": "target_too_close", "target_guid": str(target.guid)}
    if not remaining():
        return {"status": "timed_out"}

    before_shields = _shields(play, target.guid)
    before_credit = {row["quest_id"]: row["count"] for row in _progress(play, kind)} if kind in _DUMMIES else {}

    def gained_credit():
        return any(row["count"] > before_credit.get(row["quest_id"], row["count"])
                   for row in _progress(play, kind)) if before_credit else False

    if kind:
        play.face(point)
    # Thrust has CAST_BY_CHARMER in build 18414, so the server names the rider.
    cast = vehicles.cast(world, action["spell_id"], action["slot"], vehicle, target.guid if kind else None,
                         destination=None, elevation=None, speed=None, timeout=min(5, remaining()),
                         caster_guid=world.char_guid if verb == "thrust" else vehicle)
    details = {"target": kind, "target_guid": str(target.guid), "cast": cast}
    if cast["status"] != "executed":
        return dict(details, status=cast["status"])

    ready_at = time.monotonic() + _SHARED_MOUNT_RECOVERY
    play._wait(lambda: blocked() or gained_credit() or _shields(play, target.guid) != before_shields,
               min(2.5, remaining()))
    # Preserve the vulnerability window by letting the next mount action clear the shared recovery.
    if verb != "thrust":
        play._wait(lambda: blocked() or time.monotonic() >= ready_at,
                   min(remaining(), max(0.0, ready_at - time.monotonic())), step=0.05)
    shields = _shields(play, target.guid)
    duel = world.joust_duel.snapshot(world) if dueling else None
    if duel is not None and duel["status"] in ("won", "ended"):
        result = duel["status"]
        details["duel"] = duel
    elif gained_credit():
        result = "credit_earned"
    elif shields < before_shields:
        result = "shield_removed"
    elif verb == "defend" and shields > before_shields:
        result = "defended"
    else:
        result = "executed"
    return dict(details, status=result, previous_shields=before_shields, shields=shields,
                training=_progress(play, kind) if kind in _DUMMIES else [])


def execute(world, args, inventory_field):
    usage = ("usage: joust status | lance | mount [GUID] | challenge ENTRY_OR_GUID | defend | strike "
             "thrust|shield-breaker|charge [duel|charge] [timeout=SECONDS]")
    if not args:
        raise ValueError(usage)
    command, *options = args
    timeout = float(options.pop().partition("=")[2]) if options and options[-1].startswith("timeout=") else DEFAULT_TIMEOUT
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    if command == "strike" and options and options[0] in _DEFAULT_TARGET:
        if not (len(options) == 1 or options[1:] == ["duel"] or options == ["shield-breaker", "charge"]):
            raise ValueError(usage)
    elif command in ("mount", "challenge"):
        if not (command == "mount" and not options or len(options) == 1 and
                options[0].isascii() and options[0].isdecimal()):
            raise ValueError(usage)
    elif command not in ("status", "lance", "defend") or options:
        raise ValueError(usage)

    end = time.monotonic() + timeout

    def remaining():
        return max(0.0, end - time.monotonic())

    entry, ridden_entry = _MOUNTS.get(FACTION_BY_RACE.get(world.char_race), (None, None))
    if world.map_id != MAP_ID:
        result = {"status": "outside_northrend"}
    elif command == "status":
        result = _status(world, entry, inventory_field)
    elif command == "lance":
        result = _lance(world, remaining, inventory_field)
    elif command == "mount":
        result = _mount(world, entry, ridden_entry, int(options[0]) if options else None, remaining, inventory_field)
    elif command == "challenge":
        result = world.joust_duel.challenge(world, int(options[0]), remaining)
    elif command == "defend":
        result = _strike(world, ridden_entry, "defend", None, remaining)
    else:
        verb = options[0]
        result = _strike(world, ridden_entry, verb, options[1] if len(options) == 2 else _DEFAULT_TARGET[verb], remaining)
    emit_data(world, "joust_result", dict(result, action=command, map_id=world.map_id))
