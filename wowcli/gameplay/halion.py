"""Follow Halion's Twilight Portals and confirm the player's realm."""

import math
import time

from wowcli.gameplay import vehicle_ride, world_view
from wowcli.session import emit_data


MAP = 724
PHASE_AURA = 74807
BOSSES = {"physical": 39863, "twilight": 40142}
PORTALS = {"enter": (202794, 202795), "leave": (202796,)}
TARGET = {"enter": "twilight", "leave": "physical"}
RANGE = 3.
TIMEOUT = 15.
_USAGE = "usage: halion status | enter|leave [GUID] [timeout=SECONDS]"


MATERIAL, TWILIGHT, DISPLAY = 5049, 5050, 5051
FIELDS = {MATERIAL, TWILIGHT, DISPLAY}


class Corporeality:
    """The final phase sends its two percentages as separate updates."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.fields = {}

    def snapshot(self):
        if self.fields.get(DISPLAY) != 1:
            return None
        physical, twilight = self.fields.get(MATERIAL), self.fields.get(TWILIGHT)
        if physical is None or twilight is None or physical + twilight != 100:
            return None
        return {"physical_percent": physical, "twilight_percent": twilight}

    def observe(self, world, fields):
        if fields.get(DISPLAY) == 0:
            self.reset()
            return
        for field in FIELDS:
            if field in fields and 0 <= fields[field] <= (1 if field == DISPLAY else 100):
                self.fields[field] = fields[field]


def _realm(world):
    active = world.play.combat.auras.get(world.char_guid, {})
    return "twilight" if any(a["spell_id"] == PHASE_AURA for _, a in active.values()) else "physical"


def _portals(world, action):
    rows = []
    for entry in PORTALS[action]:
        for obj in world.play.objects_of(entry, ("go",)):
            point = obj.position()
            rows.append({"entry": entry, "guid": str(obj.guid), "position": point,
                         "distance_yards": round(math.dist(world.pos, point), 2),
                         "interaction_blocks": world_view.interaction_blocks(obj.go_flags)})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _state(world):
    realm = _realm(world)
    action = "leave" if realm == "twilight" else "enter"
    bosses = [{"entry": boss.entry, "guid": str(boss.guid), "health": boss.health,
               "max_health": boss.max_health, "in_combat": bool(boss.unit_flags & 0x00080000)}
              for boss in world.play.objects_of(BOSSES[realm], ("unit",)) if boss.alive() and boss.attackable()]
    return {"realm": realm, "portal_action": action, "portals": _portals(world, action),
            "bosses": sorted(bosses, key=lambda row: (not row["in_combat"], row["guid"])),
            "corporeality": world.halion.snapshot()}


def _unavailable(world):
    if world.map_id != MAP:
        return "outside_instance"
    if world.pos is None or world.play.pending_worldport is not None or not world.play.me() or world.play.is_dead():
        return "character_unavailable"
    return None


def _cross(world, action, guid, timeout, result):
    target = TARGET[action]
    if _realm(world) == target:
        return "already_" + target
    if vehicle_ride.movement_busy(world):
        return "movement_unavailable"

    play = world.play
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0., deadline - time.monotonic())

    portal = next((row for row in _portals(world, action) if not row["interaction_blocks"]
                   and (guid is None or int(row["guid"]) == guid)), None)
    if portal is None:
        return "portal_unavailable"
    result["portal_guid"] = portal["guid"]

    def destination():
        obj = play.objs.get(int(portal["guid"]))
        if (obj and obj.kind == "go" and obj.entry == portal["entry"]
                and not world_view.interaction_blocks(obj.go_flags)):
            return obj.position()
        return None

    def interrupted():
        return _unavailable(world) or _realm(world) == target or vehicle_ride.movement_busy(world)

    if math.dist(world.pos, portal["position"]) > RANGE:
        walked = play.walk_to(destination, RANGE, "halion", [action], timeout=remaining(),
                              abort_fn=lambda: interrupted() or not remaining(), fail="return",
                              require_path=True, allow_ground_links=False)
        if interrupted():
            return _unavailable(world) or "interrupted"
        if walked != "ok" and destination() is not None:
            return "unreachable" if remaining() else "timed_out"

    point = destination()
    if point is None or math.dist(world.pos, point) > RANGE + .5:
        return "portal_unavailable"
    if not remaining():
        return "timed_out"

    world.gameobject_use(int(portal["guid"]))
    # A phase change can leave the player at the same coordinates.
    play._wait(lambda: _unavailable(world) or _realm(world) == target, min(remaining(), 6.), step=.1)
    if reason := _unavailable(world):
        return reason
    if _realm(world) != target:
        return "phase_unconfirmed"
    return "entered" if action == "enter" else "left"


def _parse(args):
    if args == ["status"]:
        return "status", None, 0.
    parts = list(args)
    timeout = TIMEOUT
    if parts and parts[-1].startswith("timeout="):
        timeout = float(parts.pop().partition("=")[2])
    if not (1 <= len(parts) <= 2 and parts[0] in PORTALS and math.isfinite(timeout) and timeout > 0):
        raise ValueError(_USAGE)
    guid = int(parts[1], 0) if len(parts) == 2 else None
    if guid is not None and not 0 < guid < 1 << 64:
        raise ValueError(_USAGE)
    return parts[0], guid, timeout


def execute(world, args):
    action, guid, timeout = _parse(args)
    result = {"action": action}
    status = _unavailable(world)
    if not status:
        status = "observed" if action == "status" else _cross(world, action, guid, timeout, result)
        if not _unavailable(world):
            result.update(_state(world))
    emit_data(world, "halion_result", dict(result, status=status, map_id=world.map_id, position=world.pos))
