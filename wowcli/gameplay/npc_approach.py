"""Keep walking to a quest giver through a temporary loss of visibility."""

from wowcli.session import emit_data


INTERACTIONS = {"goto-npc", "talk", "gossip-open", "quest-list", "accept", "quest-offer", "turnin"}


class Approach:
    def __init__(self, world, npc, predicate):
        self.world = world
        self.map_id = world.map_id
        self.npc = npc
        self.predicate = predicate
        self.hidden = False

    def _visibility(self, hidden):
        if self.hidden != hidden:
            self.hidden = hidden
            emit_data(self.world, "npc_approach", {
                "guid": str(self.npc.guid), "entry": self.npc.entry,
                "status": "out_of_view" if hidden else "visible_again",
            })

    def goal(self):
        world = self.world
        if world.map_id != self.map_id or world.on_transport:
            return None
        current = world.play.objs.get(self.npc.guid)
        if current is None:
            # An out-of-range update leaves a location hint. A destroy does not.
            point = self.npc.out_of_range_position
            if point is not None:
                self._visibility(True)
            return point
        if current.kind != "unit" or current.entry != self.npc.entry or current.deck_attachment:
            return None
        if self.predicate and not self.predicate(current):
            return None
        self.npc = current
        self._visibility(False)
        return current.position()
