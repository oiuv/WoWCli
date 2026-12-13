"""Keep walking to a quest giver through a temporary loss of visibility."""

import math
import os
from contextlib import contextmanager

from wowcli.gameplay import transports
from wowcli.gameplay.transport_deck import interaction_distance
from wowcli.session import ActionDeadlineExceeded, emit_data


INTERACTIONS = {"goto-npc", "talk", "gossip-open", "quest-list", "accept", "quest-offer", "turnin"}


def exact_guid(args, options):
    if "guid" not in options:
        return None
    guid = int(options["guid"], 0)
    if not 0 < guid < 1 << 64 or sum(arg.startswith("guid=") for arg in args) != 1:
        raise ValueError("expected one positive 64-bit GUID")
    return guid


def split_guid(args):
    """Remove an optional spawn selector before parsing positional service arguments."""
    selected = [arg[5:] for arg in args if arg.startswith("guid=")]
    if not selected:
        return args, None
    guid = exact_guid(args, {"guid": selected[0]})
    return [arg for arg in args if not arg.startswith("guid=")], guid


@contextmanager
def interaction_budget(world, verb, args, positional, options, *, quest=None):
    """Include walk preparation, searches and interaction replies in one deadline."""
    if len(positional) != 1 or not 0 < int(positional[0]) < 1 << 32:
        raise ValueError(f"expected {verb} ENTRY [guid=GUID] [timeout=S]")
    entry = int(positional[0])
    guid = exact_guid(args, options)
    if quest is None and "quest" in options:
        quest = int(options["quest"])
    timeout = float(options.get("timeout", 300))
    try:
        with world.action_budget(timeout):
            world.check_action_budget()
            yield
    except ActionDeadlineExceeded:
        if timeout and (getattr(world.play, "careful", False)
                        or os.environ.get("HEADLESS_AUTOFIGHT", "0") not in ("0", "")):
            world.play.stop_automatic_combat()
        target = f"entry={entry}" + (f" guid={guid}" if guid is not None else "")
        world.play.stuck(verb, args, f"timeout {target}", quest)


def approach(world, verb, args, entry, kind, options, timeout, stuck, default_range=3.5, *, quest=None):
    guid = exact_guid(args, options)
    radius = float(options.get("range", default_range))
    wait = float(options.get("wait", 8))
    if not math.isfinite(radius) or radius <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("range must be positive and wait non-negative")
    obj = world.play.goto_object(verb, args, entry, (kind,), radius, timeout, stuck, wait_s=wait,
                                 target_guid=guid, quest=quest)
    if obj is None or obj.position() is None:
        world.play.stuck(verb, args, f"target-gone entry={entry}", quest)
    return obj, guid, radius


@contextmanager
def dialogue_source(world, verb, args, *, with_quest=False):
    """Keep the search and subsequent dialogue under one deadline."""
    positional = [arg for arg in args if "=" not in arg]
    opts = dict(arg.split("=", 1) for arg in args if "=" in arg)
    if (len(positional) != 1 + int(with_quest) or len(args) != len(opts) + len(positional)
            or opts.keys() - {"go", "guid", "wait", "timeout"} or opts.get("go", "1") != "1"):
        suffix = " QUEST_ID" if with_quest else ""
        raise ValueError(f"usage: {verb} ENTRY{suffix} [go=1] [guid=GUID] [wait=S] [timeout=S]")
    quest = int(positional[1]) if with_quest else None
    if quest is not None and not 0 < quest < 1 << 32:
        raise ValueError("quest ID must be positive")
    is_go = "go" in opts
    opts.setdefault("timeout", "90")
    with interaction_budget(world, verb, args, positional[:1], opts, quest=quest):
        source, guid, _ = approach(world, verb, args, int(positional[0]), "go" if is_go else "unit",
                                   opts, float(opts["timeout"]), 15.0, quest=quest)
        yield source, str(guid) if guid is not None else None, is_go, quest


def execute(world, verb, args, positional, options, timeout, stuck):
    if len(positional) != 1 or not 0 < int(positional[0]) < 1 << 32:
        raise ValueError(f"usage: {verb} ENTRY [guid=GUID] [range=R] [near=X,Y,Z] [wait=S] [timeout=S]")
    entry = int(positional[0])
    kind = "unit" if verb == "goto-npc" else "go"
    obj, guid, radius = approach(world, verb, args, entry, kind, options, timeout, stuck, default_range=3)
    distance = interaction_distance(world, obj)
    frame = transports.passenger_frame(world)
    projected = frame.project(obj) if frame else {}
    result = {"command": verb, "map_id": world.map_id, "entry": entry, "kind": kind,
              "guid": str(obj.guid), "requested_guid": str(guid) if guid is not None else None,
              "range": radius, "distance": round(distance, 3), "within_range": distance <= radius,
              "target_position": projected.get("position", obj.position()),
              "position": frame.fields(world.transport_local)["position"] if frame else world.pos}
    if projected:
        result["target_position_source"] = projected["position_source"]
    emit_data(world, "goto_object_result", result)
    world.play.ok(verb, args, f"guid={obj.guid} dist={distance:.1f}")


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
