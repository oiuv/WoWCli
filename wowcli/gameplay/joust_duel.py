"""Native rival challenges and observed rewards at the Argent Tournament."""

import math

from wowcli.gameplay import inventory


_MAP_ID = 571
_HOSTILE_FACTION = 14
_RIDE_AURA = 63034
_BESTED_TEXT = 14489
_RANKS = {"valiant": (14384, 45127), "champion": (14421, 45500)}
_RIVALS = {
    entry: (city, rank, bested)
    for city, valiant, champion, bested in (
        ("Darnassus", 33559, 33738, 64805),
        ("Exodar", 33562, 33739, 64808),
        ("Gnomeregan", 33558, 33740, 64809),
        ("Ironforge", 33564, 33743, 64810),
        ("Orgrimmar", 33306, 33744, 64811),
        ("Sen'jin", 33285, 33745, 64812),
        ("Silvermoon", 33382, 33746, 64813),
        ("Stormwind", 33561, 33747, 64814),
        ("Thunder Bluff", 33383, 33748, 64815),
        ("Undercity", 33384, 33749, 64816),
    )
    for entry, rank in ((valiant, "valiant"), (champion, "champion"))
}


def _has_aura(world, spell):
    return any(aura["spell_id"] == spell
               for _, aura in world.play.combat.auras.get(world.char_guid, {}).values())


def tournament_driver(world):
    return (_has_aura(world, _RIDE_AURA) and world.play.vehicle
            and world.play.vehicle_guid is not None
            and world.play.vehicle_guid == world.play.vehicle_control_guid)


def _visible(world):
    if world.pos is None:
        return []
    units = (unit for unit in world.play.objs.values()
             if unit.kind == "unit" and unit.entry in _RIVALS and unit.alive() and unit.position() is not None)
    return sorted(units, key=lambda unit: (math.dist(world.pos, unit.position()), unit.guid))


def rivals(world, shields):
    return [{"guid": str(unit.guid), "entry": unit.entry, "city": city, "rank": rank,
             "bested": _has_aura(world, bested), "health": unit.health, "max_health": unit.max_health,
             "shields": shields(world.play, unit.guid), "position": unit.position(),
             "distance": round(math.dist(world.pos, unit.position()), 2)}
            for unit in _visible(world) for city, rank, bested in [_RIVALS[unit.entry]]]


class Duel:
    def __init__(self, faction_field):
        self.faction_field = faction_field
        self.reset()

    def reset(self):
        self.opponent_guid = self.opponent_entry = self.vehicle_guid = None
        self.status = None
        self.reward_before = self.reward_received = 0

    def _hostile(self, unit):
        return unit is not None and unit.u32(self.faction_field) == _HOSTILE_FACTION and unit.attackable()

    def snapshot(self, world):
        if self.opponent_guid is None:
            return None
        city, rank, bested = _RIVALS[self.opponent_entry]
        _, reward_item = _RANKS[rank]
        if _has_aura(world, bested):
            self.status = "won"
        if self.status == "won":
            carried = inventory.carried_counts(world.play)[reward_item]
            self.reward_received = max(self.reward_received, carried - self.reward_before)
        elif self.status in ("starting", "active"):
            opponent = world.play.objs.get(self.opponent_guid)
            if world.map_id != _MAP_ID or world.play.vehicle_control_guid != self.vehicle_guid:
                self.status = "ended"
            elif self._hostile(opponent):
                self.status = "active"
            elif self.status == "active" and opponent is not None:
                self.status = "ended"
        return {"status": self.status, "opponent_guid": str(self.opponent_guid), "entry": self.opponent_entry,
                "city": city, "rank": rank, "reward_item": reward_item, "reward_received": self.reward_received}

    def target(self, world):
        current = self.snapshot(world)
        if current is not None and current["status"] == "active":
            unit = world.play.objs.get(self.opponent_guid)
            if self._hostile(unit):
                return unit
        return None

    def challenge(self, world, requested, remaining):
        play = world.play
        current = self.snapshot(world)
        if current and current["status"] in ("starting", "active"):
            return {"status": "duel_in_progress", "duel": current}
        if not tournament_driver(world) or play.is_dead():
            return {"status": "not_on_tournament_mount"}
        unit = next((unit for unit in _visible(world) if requested in (unit.entry, unit.guid)), None)
        if unit is None:
            return {"status": "rival_unavailable"}
        guid, vehicle = unit.guid, play.vehicle_control_guid
        _, rank, bested = _RIVALS[unit.entry]
        greeting, reward_item = _RANKS[rank]
        details = {"opponent_guid": str(guid), "entry": unit.entry, "rank": rank}

        def blocked():
            return world.map_id != _MAP_ID or play.is_dead() or play.vehicle_control_guid != vehicle

        def position():
            target = play.objs.get(guid)
            return target.position() if target is not None and target.alive() else None

        if _has_aura(world, bested):
            return dict(details, status="already_bested")
        if math.dist(world.pos, unit.position()) > 4:
            reached = play.walk_to(position, 4, "joust", ["challenge", str(guid)], timeout=remaining(),
                                   abort_fn=blocked, fail="return", require_path=True)
            if reached != "ok":
                return dict(details, status="rival_unreachable" if remaining() else "timed_out")
        point = position()
        if point is None or blocked() or math.dist(world.pos, point) > 4.5:
            return dict(details, status="rival_unavailable")
        if not remaining():
            return dict(details, status="timed_out")
        world.gossip = None
        play.face(point)
        world.gossip_hello(guid)
        play._wait(lambda: blocked() or (world.gossip and world.gossip["guid"] == guid), min(5, remaining()))
        menu = world.gossip
        if blocked() or not menu or menu["guid"] != guid:
            return dict(details, status="challenge_unconfirmed")
        if menu["text"] == _BESTED_TEXT:
            return dict(details, status="already_bested")
        if menu["text"] != greeting or not any(option["id"] == 0 and not option["coded"] and not option["money"]
                                               for option in menu["options"]):
            return dict(details, status="challenge_unavailable")
        if not remaining():
            return dict(details, status="timed_out")
        self.opponent_guid, self.opponent_entry, self.vehicle_guid = guid, unit.entry, vehicle
        self.status = "starting"
        self.reward_received = 0
        self.reward_before = inventory.carried_counts(play)[reward_item]
        world.gossip_select(0, guid, menu["menu"])
        play._wait(lambda: self.snapshot(world)["status"] != "starting", min(12, remaining()))
        result = self.snapshot(world)
        return dict(details, status=result["status"] if result["status"] != "starting" else "start_unconfirmed",
                    duel=result)
