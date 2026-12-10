"""Take a named orb using ordinary Temple of Kotmogu interaction."""

import time

from wowcli.gameplay import pvp_scoreboard, pvp_temple
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 55
PICKUP_RANGE = 6.0
_PICKUP_CONFIRMATION = 9.0


def _carried_orb(world):
    match = world.pvp_match
    auras = world.play.combat.auras.get(world.char_guid, {})
    spells = {aura["spell_id"] for _, aura in auras.values()}
    for name, orb in pvp_temple.ORBS.items():
        if orb.aura in spells and match.world_states.get(orb.world_field) == 0:
            return True, name
    for marker in match.orb_carriers:
        if marker["guid"] == str(world.char_guid):
            return True, marker["orb"]
    return False, None


def _pick_up(world, name, timeout):
    if world.map_id != pvp_temple.MAP_ID:
        return {"status": "outside_temple"}
    play = world.play
    match = world.pvp_match
    orb = pvp_temple.ORBS[name]
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def unavailable():
        if (world.map_id != pvp_temple.MAP_ID or world.pos is None or play.is_dead()
                or play.vehicle or play.flight.airborne or world.on_transport):
            return "character_unavailable"
        if match.scoreboard and match.scoreboard["finished"]:
            return "match_finished"
        return None

    def state_error():
        if error := unavailable():
            return {"status": error}
        carrying, held_orb = _carried_orb(world)
        if carrying:
            return {"status": "already_held" if held_orb == name else "already_carrying", "held_orb": held_orb}
        if match.world_states.get(orb.world_field) == 0:
            return {"status": "orb_taken"}
        return None

    if result := state_error():
        return result
    reached = play.walk_to(lambda: orb.position, PICKUP_RANGE, "pvp-orb", [name],
                           timeout=remaining(), abort_fn=state_error, fail="return", require_path=True)
    if result := state_error():
        return result
    if reached != "ok":
        return {"status": "timed_out" if not remaining() else "orb_unreachable"}

    baseline = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if result := state_error():
        return result
    if baseline is None:
        return {"status": "scoreboard_unconfirmed"}

    def visible_target():
        return next((row for row in pvp_temple.visible_orbs(world, match.world_states)
                     if row["orb"] == name and row["distance"] <= PICKUP_RANGE + 1), None)

    play._wait(lambda: state_error() or visible_target() is not None, min(4, remaining()))
    if result := state_error():
        return result
    target = visible_target()
    if not remaining():
        return {"status": "timed_out"}
    if target is None:
        return {"status": "orb_unavailable"}

    world.gameobject_use(int(target["guid"]))
    result = {"orb_guid": target["guid"], "team": baseline["team"]}
    play._wait(lambda: unavailable() or _carried_orb(world)[1] == name, min(_PICKUP_CONFIRMATION, remaining()))
    if error := unavailable():
        return dict(result, status=error)
    if _carried_orb(world)[1] != name:
        if any(marker["orb"] == name and marker["guid"] != str(world.char_guid) for marker in match.orb_carriers):
            return dict(result, status="orb_taken")
        return dict(result, status="pickup_unconfirmed")

    personal = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    before = baseline["objectives"].get("orb_handles")
    after = personal["objectives"].get("orb_handles") if personal else None
    if before is None or after is None or after <= before:
        return dict(result, status="score_unconfirmed")
    return dict(result, status="picked_up", orb_handles=after)


def execute(world, args):
    if not 1 <= len(args) <= 2 or (len(args) == 2 and not args[1].startswith("timeout=")):
        raise ValueError("usage: pvp-orb COLOR [timeout=SECONDS]")
    name = args[0].lower().replace("-", "_").removesuffix("_orb") + "_orb"
    if name not in pvp_temple.ORBS:
        raise ValueError("unknown orb color. Available colors: blue, purple, green, orange")
    timeout = int(args[1].partition("=")[2]) if len(args) == 2 else DEFAULT_TIMEOUT
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    map_id = world.map_id
    result = _pick_up(world, name, timeout)
    emit_data(world, "pvp_orb_result", dict(result, orb=name, map_id=map_id))
