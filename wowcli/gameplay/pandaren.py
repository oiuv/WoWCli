"""Complete the neutral Pandaren's native faction choice on the Wandering Isle."""

import math

from wowcli.gameplay import gossip
from wowcli.session import emit_data


COMMANDS = {"faction-select", "select-faction"}
PROMPT = 0x15E0
ISLE_MAP = 860
NEUTRAL_RACE = 24
MASTER_ENTRY = 56013
QUEST = 31450
PROMPT_OPTION = "I'm ready to choose my destiny."
FACTIONS = {"horde": (0, 26, 1), "alliance": (1, 25, 0)}


class FactionSelection:
    def __init__(self):
        self.pending = False

    def receive(self, world, body):
        if not body and world.map_id == ISLE_MAP and world.char_race == NEUTRAL_RACE:
            self.pending = True
            emit_data(world, "faction_prompt", {"map_id": world.map_id, "race_id": world.char_race,
                                                "quest_id": QUEST, "choices": list(FACTIONS)})

    def execute(self, world, args):
        name = args[0].lower() if len(args) == 1 else None
        name = {"0": "horde", "1": "alliance"}.get(name, name)
        if name not in FACTIONS:
            raise ValueError("usage: faction-select horde|alliance")
        choice, race, map_id = FACTIONS[name]
        play = world.play
        before = play.cross_map_arrival
        result = {"faction": name, "quest_id": QUEST}
        if world.char_race != NEUTRAL_RACE:
            status = "already_selected" if world.char_race == race else "not_neutral"
        elif world.map_id != ISLE_MAP:
            status = "not_on_wandering_isle"
        elif not self._available(world):
            status = "character_unavailable"
        elif play.quest_status(QUEST) != "incomplete":
            status = "quest_required"
        else:
            status = None if self.pending else self._open_prompt(world)
            if status is None and (world.map_id != ISLE_MAP or world.char_race != NEUTRAL_RACE
                                   or not self._available(world) or play.quest_status(QUEST) != "incomplete"):
                status = "character_unavailable"
            if status is None:
                self.pending = False
                world.select_faction(choice)
                play._wait(lambda: world.char_race == race and play.cross_map_arrival is not before, 15.0)
                arrival = play.cross_map_arrival
                if arrival is not None and arrival is not before:
                    result["arrival"] = arrival
                    status = "confirmed" if world.map_id == arrival["map_id"] == map_id and world.char_race == race else "unexpected_arrival"
                else:
                    status = "unconfirmed"
        emit_data(world, "faction_selection_result", dict(result, status=status, map_id=world.map_id,
                                                          race_id=world.char_race))

    @staticmethod
    def _available(world):
        play = world.play
        return (world.pos is not None and play.pending_worldport is None and not play.is_dead()
                and not play.rooted and not play.on_taxi() and not play.vehicle
                and not world.on_transport and not play.flight.airborne)

    def _open_prompt(self, world):
        play = world.play
        master = play.nearest(MASTER_ENTRY, ("unit",))
        if master is None:
            return "master_unavailable"

        def ready_here():
            return world.map_id == ISLE_MAP and self._available(world)

        if math.dist(world.pos, master.position()) > 3.0:
            status = play.walk_to(master.position, 3.0, "faction-select", [], timeout=30.0,
                                  abort_fn=lambda: not ready_here(), fail="return", require_path=True)
            if status != "ok" or not ready_here():
                return "master_unreachable"
        world.gossip = None
        play.face(master.position())
        world.gossip_hello(master.guid)
        play._wait(lambda: world.gossip is not None or not ready_here(), 6.0)
        menu = world.gossip
        option = gossip.free_text_option(menu, PROMPT_OPTION) if menu and menu["guid"] == master.guid else None
        if not ready_here() or option is None:
            return "gossip_option_unavailable"
        world.gossip_select(option["id"], master.guid, menu["menu"])
        play._wait(lambda: self.pending or not ready_here(), 6.0)
        return None if self.pending else "prompt_unconfirmed"
