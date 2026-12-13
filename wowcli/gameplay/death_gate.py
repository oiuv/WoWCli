"""Use the death knight's own, newly summoned Death Gate and verify travel."""

import math
import time

from wowcli.gameplay import world_view
from wowcli.session import emit_data


SPELL = 50977
ENTRY = 190942
GATE_EFFECTS = {52751, 53822}
ACHERUS = {"map_id": 0, "position": (2359.64, -5662.41, 382.28)}
DEFAULT_TIMEOUT = 25.0


def _at(landing, location):
    return (location is not None and location["map_id"] == landing["map_id"]
            and math.dist(location["position"], landing["position"]) <= 5.0)


class DeathGate:
    def __init__(self):
        self.departure = None
        self.pending = None

    def observe(self, guid, cast):
        if self.pending is not None and cast["spell_id"] in GATE_EFFECTS:
            if cast["caster_guid"] == str(guid) and str(guid) in cast["hits"]:
                self.pending.add(cast["spell_id"])

    def travel(self, world, owner_field, timeout):
        play = world.play
        if play.char_class != 6:
            return {"status": "not_death_knight"}
        if SPELL not in play.known_spells:
            return {"status": "not_learned", "spell_id": SPELL}
        if play.is_dead():
            return {"status": "dead"}
        cooldown = play.combat.blocking_cooldown(world.char_guid, spell_id=SPELL)
        if cooldown:
            return {"status": "cooldown", "cooldown": cooldown}

        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        previous = set(play.objs)
        cast = world.casts.run(world, SPELL, None, timeout)
        if cast["status"] != "executed":
            return {"status": cast["status"], "cast": cast}

        def summoned():
            return next((obj for obj in play.objects_of(ENTRY, ("go",))
                         if obj.guid not in previous and obj.go_type == 22
                         and obj.u64(owner_field) == world.char_guid), None)

        result = {"cast": cast}
        play._wait(summoned, remaining(), step=0.05)
        gate = summoned()
        if gate is None:
            return dict(result, status="gate_unconfirmed")
        result["gate_guid"] = str(gate.guid)
        blocks = world_view.interaction_blocks(gate.go_flags)
        if blocks:
            return dict(result, status="gate_blocked", blocks=blocks)
        position = gate.position()
        if not position or not world.pos or math.dist(position, world.pos) > 5.0:
            return dict(result, status="out_of_range")
        if not remaining():
            return dict(result, status="timed_out")

        origin = {"map_id": world.map_id, "position": world.pos}
        result["from"] = origin
        previous_arrival = play.teleport_arrival

        def arrived():
            current = play.teleport_arrival
            return (current is not None and current is not previous_arrival
                    and current["map_id"] == world.map_id and self.pending == GATE_EFFECTS)

        self.pending = set()
        try:
            world.gameobject_use(gate.guid)
            play._wait(arrived, remaining(), step=0.05)
            result["effects"] = sorted(self.pending)
            if not arrived():
                return dict(result, status="arrival_unconfirmed")
            landing = play.teleport_arrival
        finally:
            self.pending = None

        if _at(landing, ACHERUS):
            destination = "acherus"
            self.departure = origin
        else:
            destination = "departure" if _at(landing, self.departure) else "other"
            self.departure = None
        return dict(result, status="arrived", destination=destination, arrival=landing)

    def execute(self, world, args, owner_field):
        if len(args) > 1 or (args and not args[0].startswith("timeout=")):
            raise ValueError("usage: death-gate [timeout=SECONDS]")
        timeout = float(args[0].split("=", 1)[1]) if args else DEFAULT_TIMEOUT
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        emit_data(world, "death_gate", self.travel(world, owner_field, timeout))
