"""Use Kalecgos's temporary Spectral Rift and verify the player's floor."""

import math
import time

from wowcli.gameplay import vehicle_ride, world_view
from wowcli.session import emit_data


MAP = 580
KALECGOS, RIFT = 24850, 187055
IN_COMBAT = 0x00080000
SPECTRAL_REALM = 46021
EXHAUSTION = 44867
# boss_kalecgos.cpp uses a 75-yard arena and two overlapping floors.
CENTER = (1705., 930.)
DRAGON_Z, SPECTRAL_Z = 53.079, -74.558
RANGE = 3.
TIMEOUT = 35.
_USAGE = "usage: kalecgos status | enter [GUID] [timeout=SECONDS]"


def _floor(point):
    if point is not None and math.dist(point[:2], CENTER) < 75:
        if abs(point[2] - DRAGON_Z) <= 5:
            return "dragon"
        if abs(point[2] - SPECTRAL_Z) <= 5:
            return "spectral"
    return None


def _auras(world):
    return {a["spell_id"]: a["remaining_ms"] for a in world.play.combat.snapshot(world.char_guid)["auras"]
            if a["spell_id"] in (SPECTRAL_REALM, EXHAUSTION)}


def _rifts(world):
    rows = []
    for obj in world.play.objects_of(RIFT, ("go",)):
        point = obj.position()
        if _floor(point) == "dragon":
            rows.append({"guid": str(obj.guid), "position": point,
                         "distance_yards": round(math.dist(world.pos, point), 2),
                         "interaction_blocks": world_view.interaction_blocks(obj.go_flags)})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _state(world):
    auras = _auras(world)
    return {"floor": _floor(world.pos), "rifts": _rifts(world),
            "spectral_aura": SPECTRAL_REALM in auras, "spectral_remaining_ms": auras.get(SPECTRAL_REALM),
            "exhausted": EXHAUSTION in auras, "exhaustion_remaining_ms": auras.get(EXHAUSTION)}


def _unavailable(world):
    if world.map_id != MAP:
        return "outside_instance"
    if world.pos is None or world.play.pending_worldport is not None or not world.play.me() or world.play.is_dead():
        return "character_unavailable"
    return None


def _blocked(world):
    if reason := _unavailable(world):
        return reason
    floor = _floor(world.pos)
    if floor is None:
        return "outside_encounter"
    auras = _auras(world)
    if EXHAUSTION in auras:
        return "exhausted"
    if floor == "spectral":
        return "already_inside"
    if SPECTRAL_REALM in auras:
        return "wrong_floor"
    if vehicle_ride.movement_busy(world):
        return "movement_unavailable"
    return None


def _enter(world, guid, timeout, result):
    play = world.play
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0., deadline - time.monotonic())

    def select():
        return next((row for row in _rifts(world) if not row["interaction_blocks"]
                     and (guid is None or int(row["guid"]) == guid)), None)

    if reason := _blocked(world):
        return reason
    # Spectral Blast normally creates a new rift every 20 to 25 seconds.
    bosses = play.objects_of(KALECGOS, ("unit",))
    if guid is None and not select() and any(b.unit_flags & IN_COMBAT for b in bosses):
        play._wait(lambda: _blocked(world) or select(), remaining(), step=.2)
        if reason := _blocked(world):
            return reason
    chosen = select()
    if not chosen:
        return "rift_unavailable" if remaining() else "timed_out"
    result["rift_guid"] = chosen["guid"]

    def destination():
        for row in _rifts(world):
            if row["guid"] == chosen["guid"] and not row["interaction_blocks"]:
                return row["position"]
        return None

    if math.dist(world.pos, chosen["position"]) > RANGE:
        walk = play.walk_to(destination, RANGE, "kalecgos", ["enter"], timeout=remaining(),
                            abort_fn=lambda: _blocked(world) or not remaining(), fail="return",
                            require_path=True, allow_ground_links=False)
        if reason := _blocked(world):
            return reason
        if walk != "ok" and destination() is not None:
            return "rift_unreachable" if remaining() else "timed_out"

    point = destination()
    if point is None or math.dist(world.pos, point) > RANGE + .5:
        return "rift_unavailable"
    if not remaining():
        return "timed_out"

    previous = play.teleport_arrival
    world.gameobject_use(int(chosen["guid"]))

    def transferred():
        return play.teleport_arrival is not previous and SPECTRAL_REALM in _auras(world)

    play._wait(lambda: _unavailable(world) or transferred(), min(remaining(), 5.), step=.1)
    if reason := _unavailable(world):
        return reason
    if not transferred():
        return "transfer_unconfirmed"
    return "arrived" if _floor(world.pos) == "spectral" else "wrong_floor"


def _parse(args):
    if args == ["status"]:
        return "status", None, 0.
    parts = list(args)
    timeout = TIMEOUT
    if parts and parts[-1].startswith("timeout="):
        timeout = float(parts.pop().partition("=")[2])
    if not (1 <= len(parts) <= 2 and parts[0] == "enter" and math.isfinite(timeout) and timeout > 0):
        raise ValueError(_USAGE)
    guid = int(parts[1], 0) if len(parts) == 2 else None
    if guid is not None and not 0 < guid < 1 << 64:
        raise ValueError(_USAGE)
    return "enter", guid, timeout


def execute(world, args):
    action, guid, timeout = _parse(args)
    result = {"action": action}
    status = _unavailable(world)
    if not status:
        status = "observed" if action == "status" else _enter(world, guid, timeout, result)
        if not _unavailable(world):
            result.update(_state(world))
    emit_data(world, "kalecgos_result", dict(result, status=status, map_id=world.map_id, position=world.pos))
