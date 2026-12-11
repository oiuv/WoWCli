"""Pick up and plant seaforium through ordinary Strand gameplay."""

import time

from wowcli.gameplay import pvp_scoreboard, pvp_strand
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 85
CARRY_AURA = 52415
PLANT_SPELL = 52410
_PICKUP_RANGE = 3.0
_PLANT_RANGE = 6.0
_BLAST_WAIT = 16.0
_GO_BYTES_1 = 0x012  # Byte 3 is the destructible building's 0-255 health bar.


def _holding(world):
    auras = world.play.combat.auras.get(world.char_guid, {})
    return any(aura["spell_id"] == CARRY_AURA for _, aura in auras.values())


def _take(world, remaining, blocked):
    if _holding(world):
        return {"status": "already_carrying"}

    def piles():
        return pvp_strand.visible_objects(world, {pvp_strand.SEAFORIUM_PILE_ENTRY})

    target = next(iter(piles()), None)
    if target is None:
        return {"status": "pile_unavailable"}
    guid = target["guid"]
    play = world.play
    if target["distance"] > _PICKUP_RANGE:
        reached = play.walk_to(lambda: target["position"], _PICKUP_RANGE, "pvp-seaforium", ["take"],
                               timeout=remaining(), abort_fn=blocked, fail="return", require_path=True)
        if error := blocked():
            return {"status": error}
        if reached != "ok":
            return {"status": "timed_out" if not remaining() else "pile_unreachable"}

    pile = next((row for row in piles() if row["guid"] == guid), None)
    if pile is None:
        return {"status": "pile_unavailable"}
    if pile["distance"] > _PICKUP_RANGE + 1:
        return {"status": "pile_unreachable"}
    if not remaining():
        return {"status": "timed_out"}

    world.gameobject_use(int(guid))
    play._wait(lambda: blocked() or _holding(world), min(6, remaining()))
    status = blocked() or ("picked_up" if _holding(world) else "pickup_unconfirmed")
    return {"status": status, "pile_guid": guid}


def _plant(world, gate, baseline, remaining, blocked):
    match = world.pvp_match
    play = world.play
    state = match.objective_icons.get(gate)
    if state == "destroyed":
        return {"status": "already_destroyed", "gate_state": state}
    if state is None:
        return {"status": "gate_state_unconfirmed"}
    if not _holding(world):
        return {"status": "not_carrying"}

    def visible_gate():
        rows = pvp_strand.visible_objects(world, {pvp_strand.GATE_ENTRIES[gate]})
        return next(iter(rows), None)

    def stop_approach():
        if error := blocked():
            return error
        if match.objective_icons.get(gate) == "destroyed":
            return "already_destroyed"
        return None if _holding(world) else "not_carrying"

    target = visible_gate()
    if target is None:
        return {"status": "gate_unavailable"}
    if target["distance"] > _PLANT_RANGE:
        x, y, z = target["position"]
        # All six gates face the beach. Stop on the attacking side of the closed gate.
        approach = (x + 4, y, z)
        reached = play.walk_to(lambda: approach, 1.5, "pvp-seaforium", ["plant", gate],
                               timeout=remaining(), abort_fn=stop_approach, fail="return", require_path=True)
        if error := stop_approach():
            return {"status": error}
        if reached != "ok":
            return {"status": "timed_out" if not remaining() else "gate_unreachable"}

    target = visible_gate()
    if target is None or target["distance"] > _PLANT_RANGE:
        return {"status": "gate_unreachable"}
    if not remaining():
        return {"status": "timed_out"}

    guid = int(target["guid"])

    def gate_health():
        obj = play.objs.get(guid)
        word = obj.u32(_GO_BYTES_1, None) if obj is not None else None
        return word >> 24 if word is not None else None

    previous_health = gate_health()

    def took_damage():
        health = gate_health()
        return (previous_health is not None and health is not None and health < previous_health) or (
            state == "intact" and match.objective_icons.get(gate) == "damaged")

    play.face(target["position"])
    world.cast(PLANT_SPELL, dest=target["position"])
    play._wait(lambda: blocked() or match.objective_icons.get(gate) == "destroyed" or
               (not _holding(world) and took_damage()), min(_BLAST_WAIT, remaining()))
    current = match.objective_icons.get(gate)
    details = {"previous_state": state, "gate_state": current, "gate_guid": target["guid"]}
    health = gate_health()
    if previous_health is not None and health is not None:
        details["previous_gate_health_pct"] = round(previous_health * 100 / 255, 1)
        details["gate_health_pct"] = round(health * 100 / 255, 1)
    if error := blocked():
        return dict(details, status=error)
    if current == "destroyed":
        personal = pvp_scoreboard.refresh_player(world, min(5, remaining()), allow_finished=True)
        before = baseline["objectives"].get("gates_destroyed")
        after = personal["objectives"].get("gates_destroyed") if personal else None
        if before is not None and after is not None and after > before:
            return dict(details, status="destroyed", gates_destroyed=after)
        return dict(details, status="destruction_unconfirmed")
    if not _holding(world) and took_damage():
        return dict(details, status="damaged")
    return dict(details, status="blast_unconfirmed")


def _run(world, action, gate, timeout):
    if world.map_id != pvp_strand.MAP_ID:
        return {"status": "outside_strand"}
    deadline = time.monotonic() + timeout
    attacker = world.pvp_match.objective_icons.get("attacking_team")

    def blocked():
        return pvp_strand.round_block(world, attacker)

    def remaining():
        return max(0.0, deadline - time.monotonic())

    if error := blocked():
        return {"status": error}
    baseline = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if error := blocked():
        return {"status": error}
    if baseline is None:
        return {"status": "scoreboard_unconfirmed"}
    team = baseline["team"]
    if attacker is None:
        return {"status": "round_unconfirmed", "team": team}
    if team != attacker:
        return {"status": "not_attacking_team", "team": team}
    result = _take(world, remaining, blocked) if action == "take" else _plant(
        world, gate, baseline, remaining, blocked)
    return dict(result, team=team)


def execute(world, args):
    usage = "usage: pvp-seaforium take|plant [GATE] [timeout=SECONDS]"
    if not args or args[0] not in ("take", "plant"):
        raise ValueError(usage)
    action, *options = args
    timeout = DEFAULT_TIMEOUT
    if options and options[-1].startswith("timeout="):
        timeout = int(options.pop().partition("=")[2])
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    if len(options) != (1 if action == "plant" else 0):
        raise ValueError(usage)
    gate = options[0].lower().replace("-", "_") if options else None
    if gate is not None and gate not in pvp_strand.GATE_ENTRIES:
        raise ValueError("choose " + ", ".join(pvp_strand.GATE_ENTRIES))

    map_id = world.map_id
    result = _run(world, action, gate, timeout)
    if gate is not None:
        result["gate"] = gate
    emit_data(world, "pvp_seaforium_result", dict(result, action=action, map_id=map_id))
