"""Follow one observed escort NPC and report its quest and visibility state."""

import math
import time

from wowcli.session import emit_data


COMMANDS = {"escort-track", "escort-state", "escort-follow"}
QUEST_OUTCOMES = {"complete": "completed", "rewarded": "rewarded", "failed": "quest_failed"}


def positive_number(value, label):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label} must be a positive finite number")
    return number


class Escort:
    def __init__(self, world, target, quest):
        self.guid = target.guid
        self.entry = target.entry
        self.quest = quest
        self.name = (world.quest_discovery.creatures.get(self.entry) or {}).get("name")
        self.last_seen = None
        self.alive = None
        self.quest_was_active = False
        self.last_change = None

    def target(self, world):
        return world.play.objs.get(self.guid)

    def snapshot(self, world):
        target = self.target(world)
        position = target.position() if target is not None else None
        if position is not None:
            self.last_seen = {"map": world.map_id, "position": position}
            if target.max_health > 0:
                self.alive = target.alive()
        else:
            remembered = world.play.last_seen.get(("unit", self.entry), {}).get(self.guid)
            if remembered:
                map_id, coords = remembered
                self.last_seen = {"map": map_id, "position": coords}

        quest_status = world.play.quest_status(self.quest) if self.quest is not None else None
        if quest_status in ("incomplete", "complete", "failed"):
            self.quest_was_active = True
        distance = math.dist(world.pos, position) if world.pos is not None and position is not None else None
        target_status = "out_of_view"
        if position is not None:
            target_status = "dead" if self.alive is False else "visible"
        return {
            "guid": str(self.guid), "entry": self.entry, "name": self.name,
            "target_status": target_status,
            "last_seen": self.last_seen, "last_seen_alive": self.alive,
            "distance_yards": round(distance, 2) if distance is not None else None,
            "health": target.health if position is not None and target.max_health > 0 else None,
            "max_health": target.max_health if position is not None and target.max_health > 0 else None,
            "quest": self.quest, "quest_status": quest_status,
        }

    def observe(self, world):
        current = self.snapshot(world)
        change = (current["target_status"], current["health"], current["max_health"], current["quest_status"])
        if change != self.last_change:
            self.last_change = change
            emit_data(world, "escort_changed", current)
        return current

    def outcome(self, world, deadline):
        if self.quest is not None:
            status = world.play.quest_status(self.quest)
            if status in QUEST_OUTCOMES:
                return QUEST_OUTCOMES[status]
            if status == "none" and self.quest_was_active:
                return "quest_removed"
        if self.alive is False:
            return "target_dead"
        if world.play.is_dead():
            return "player_dead"
        if time.monotonic() >= deadline:
            return "timed_out"
        return None

    def follow(self, world, *, distance, timeout, lost, fight):
        play = world.play
        deadline = time.monotonic() + timeout
        lost_until = None
        legs = 0
        start = world.pos

        def finished():
            return self.outcome(world, deadline) is not None

        def live_position():
            target = self.target(world)
            return target.position() if target is not None else None

        while True:
            current = self.observe(world)
            status = self.outcome(world, deadline)
            if status is not None:
                break

            position = live_position()
            goal = live_position
            if position is None:
                if lost_until is None:
                    lost_until = time.monotonic() + lost
                if time.monotonic() >= lost_until:
                    status = "target_lost"
                    break
                seen = current["last_seen"]
                position = seen["position"] if seen and seen["map"] == world.map_id else None
                goal = lambda: position if live_position() is None else None
            else:
                lost_until = None
                if fight and play.fight_nearby("escort-follow", [], 12, self.quest, protect=self.guid,
                                               radius=25.0, abort_fn=finished):
                    continue

            remaining = min(deadline, lost_until) - time.monotonic() if lost_until else deadline - time.monotonic()
            if world.pos is not None and position is not None and math.dist(world.pos, position) > distance:
                leg = min(remaining, 5.0)
                if leg > 0:
                    legs += 1
                    play.walk_to(goal, distance * 0.75, "escort-follow", [], timeout=leg, stuck_s=leg,
                                 abort_fn=finished, quest=self.quest, fail="return")
            if remaining > 0:
                world.pump(min(0.35, remaining))

        emit_data(world, "escort_follow_result", {
            "status": status, "movement_legs": legs, "start_position": start, "end_position": world.pos,
            "escort": self.snapshot(world),
        })


def execute(world, verb, args, options):
    if verb == "escort-track":
        if len(args) != 1 or set(options) - {"quest"}:
            raise ValueError("usage: escort-track NPC_GUID|off [quest=QUEST_ID]")
        if args[0].lower() == "off":
            if options:
                raise ValueError("escort-track off does not take options")
            world.escort = None
            emit_data(world, "escort_track", {"status": "inactive"})
            return
        guid = int(args[0], 0)
        target = world.play.objs.get(guid)
        if target is None or target.kind != "unit" or target.position() is None:
            raise ValueError("choose a visible NPC GUID from nearby")
        quest = int(options["quest"]) if "quest" in options else None
        if quest is not None and not 0 < quest <= 0xFFFFFFFF:
            raise ValueError("quest ID is out of range")
        world.escort = Escort(world, target, quest)
        emit_data(world, "escort_track", {"status": "tracking", "escort": world.escort.snapshot(world)})
        return

    if verb == "escort-state":
        if args or options:
            raise ValueError("escort-state does not take arguments")
        row = world.escort.snapshot(world) if world.escort else None
        emit_data(world, "escort_state", {"status": "tracking" if row else "inactive", "escort": row})
        return

    if args or set(options) - {"range", "timeout", "lost", "fight"}:
        raise ValueError("usage: escort-follow [range=YARDS] [timeout=SECONDS] [lost=SECONDS] [fight=0|1]")
    if world.escort is None:
        raise ValueError("select the escort NPC with escort-track first")
    if options.get("fight", "1") not in ("0", "1"):
        raise ValueError("fight must be 0 or 1")
    if world.escort.quest is not None and world.play.quest_status(world.escort.quest) == "none":
        raise ValueError("accept the tracked quest before following")
    world.escort.follow(world, distance=positive_number(options.get("range", 7), "range"),
                        timeout=positive_number(options.get("timeout", 600), "timeout"),
                        lost=positive_number(options.get("lost", 20), "lost"),
                        fight=options.get("fight", "1") == "1")
