"""Read public unit selections and copy a visible target without attacking."""

import math
import struct
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


COMMANDS = {"target", "target-state", "assist", "focus"}


BREAK_TARGET, CLEAR_TARGET = 0x021A, 0x1061
_DISMISS = {
    BREAK_TARGET: ((2, 3, 7, 5, 4, 6, 0, 1), (2, 1, 3, 0, 7, 4, 6, 5)),
    CLEAR_TARGET: ((6, 2, 0, 4, 7, 1, 3, 5), (4, 0, 3, 5, 2, 7, 6, 1)),
}


class Selection:
    def __init__(self):
        self.pending = None
        self.deadline = 0.
        self.last_break = None

    def requested(self, guid):
        self.pending = guid
        self.deadline = time.monotonic() + 2.

    def observe(self, guid):
        if guid == self.pending:
            self.pending = None

    def receive(self, world, field, opcode, reader):
        masks, order = _DISMISS[opcode]
        target = PacketGuid()
        target.masks(reader, masks)
        target.seqs(reader, order)
        guid = target.value()
        if not guid or reader.remaining():
            raise ValueError("invalid forced target change")
        # Nearby players also receive these packets. An explicit change in
        # flight takes precedence over an older selection in the unit fields.
        selected = _selection(world, field, world.char_guid)
        if self.pending is not None and time.monotonic() < self.deadline:
            selected = self.pending
        if selected != guid:
            return
        world.set_selection(0)
        self.last_break = {"target_guid": str(guid), "request_sent": True,
                           "reason": "break_target" if opcode == BREAK_TARGET else "clear_target"}
        emit_data(world, "target_break", self.last_break)


def resolve(world, token):
    key = token.casefold()
    if key == "self":
        return world.char_guid
    if key in ("npc", "go", "corpse"):
        return world.obj_guid(key) or None
    if key.startswith("-"):
        raise ValueError("expected a positive GUID")
    guid = world.resolve_target(token)
    if guid is None:
        matches = [g for g, name in world.social.names.items()
                   if g in world.play.objs and name and name.casefold() == key]
        return matches[0] if len(matches) == 1 else None
    if guid > 0xFFFFFFFFFFFFFFFF:
        raise ValueError("GUID out of range")
    return guid


def known_friendly(world, local_faction, other_faction):
    """Check observed friendly reputation or a known alliance between templates."""
    catalog = world.client_catalog
    if not local_faction or not other_faction:
        return False
    if catalog is None:
        return local_faction == other_faction
    try:
        if not catalog.faction_templates_friendly(local_faction, other_faction):
            return False
        faction = catalog.vendor_faction(other_faction)
    except (OSError, ValueError, struct.error):
        return local_faction == other_faction
    forced = world.reputation.reactions.get(faction)
    if forced is not None:
        return forced >= 4
    reputation = world.reputation.for_faction(world, faction) if faction else None
    return not reputation or not reputation["at_war"]


def visible_unit(world, token):
    guid = resolve(world, token) if token is not None else world.char_guid
    unit = world.play.objs.get(guid)
    if not unit or unit.kind not in ("unit", "player"):
        raise ValueError("choose a visible player or unit")
    return unit


def watch_args(world, args, verb):
    """Parse a visible unit and optional wait shared by combat observations."""
    wait = None
    if args and args[-1].startswith("wait="):
        wait = float(args[-1].split("=", 1)[1])
        if not math.isfinite(wait) or wait <= 0:
            raise ValueError("wait must be finite and positive")
        args = args[:-1]
    if len(args) > 1 or (args and "=" in args[0]):
        raise ValueError(f"usage: {verb} [NAME_OR_GUID] [wait=SECONDS]")
    return visible_unit(world, args[0] if args else None), wait


def _selection(world, field, source):
    obj = world.play.objs.get(source)
    if obj is None or obj.kind not in ("player", "unit"):
        return None
    return obj.u64(field)


def _describe(world, field, guid):
    if not guid:
        return None
    obj = world.play.objs.get(guid)
    info = {"guid": str(guid), "visible": obj is not None}
    if obj is None:
        return info
    # The realm does not echo every local step into the player's tracked object.
    position = world.pos if guid == world.char_guid else obj.position()
    info.update(kind=obj.kind, entry=obj.entry, position=position)
    if position and world.pos:
        info["distance"] = round(math.dist(world.pos, position), 2)
    if obj.kind in ("player", "unit"):
        selected = obj.u64(field)
        info.update(health=obj.health, max_health=obj.max_health, alive=obj.alive(),
                    target_guid=str(selected) if selected else None)
    if obj.kind == "player":
        info["name"] = world.char_name if guid == world.char_guid else world.social.names.get(guid)
        if not info["name"] and world.party.group:
            info["name"] = next((row["name"] for row in world.party.group["members"]
                                 if row["guid"] == str(guid)), None)
    return info


def _snapshot(world, field, source):
    selected = _selection(world, field, source)
    if source is None:
        status = "unknown_source"
    elif not source:
        status = "no_source"
    elif selected is None:
        status = "not_a_unit" if source in world.play.objs else "source_not_visible"
    elif not selected:
        status = "no_target"
    elif selected not in world.play.objs:
        status = "target_not_visible"
    else:
        status = "observed"
    return {"status": status, "source_guid": str(source) if source else None,
            "target": _describe(world, field, selected)}


def select(world, field, guid):
    result = {"request_sent": False, "requested_guid": str(guid) if guid else None}
    if guid is None:
        return dict(result, status="unknown_target")
    if _selection(world, field, world.char_guid) == guid:
        return dict(result, status="unchanged")
    world.set_selection(guid)
    confirmed = world.play._wait(lambda: _selection(world, field, world.char_guid) == guid, 2.0)
    status = "selected" if guid else "cleared"
    return dict(result, request_sent=True, status=status if confirmed else "unconfirmed")


def _focus(world, field, args):
    if not args:
        guid = world.unit_focus_guid
        status = "observed" if guid in world.play.objs else "not_visible"
        if guid is None:
            status = "empty"
    elif args[0].casefold() in ("clear", "0"):
        world.unit_focus_guid = None
        status = "cleared"
    else:
        guid = resolve(world, args[0])
        if guid is None:
            status = "unknown_target"
        elif guid not in world.play.objs:
            status = "not_visible"
        elif _selection(world, field, guid) is None:
            status = "not_a_unit"
        else:
            world.unit_focus_guid = guid
            status = "set"
    return {"status": status, "focus": _describe(world, field, world.unit_focus_guid)}


def execute(world, field, command, args, *, reaction_view=None):
    if command == "focus":
        if len(args) > 1:
            raise ValueError("usage: focus [NAME_OR_GUID|@target|clear]")
        emit_data(world, "focus_state", _focus(world, field, args))
        return
    if len(args) > 1 or (command == "target" and not args):
        raise ValueError("usage: target NAME_OR_GUID|self|clear | target-state [NAME_OR_GUID] | assist [NAME_OR_GUID]")
    if command == "target-state":
        source = resolve(world, args[0]) if args else world.char_guid
        view = _snapshot(world, field, source)
        target = view["target"]
        if reaction_view is not None and target is not None and target.get("kind") == "unit":
            target["reaction"] = reaction_view.describe(world.play.objs[int(target["guid"])])
        if source == world.char_guid and world.play.selection.last_break:
            view["last_break"] = world.play.selection.last_break
        emit_data(world, "target_state", view)
        return
    if command == "assist":
        source = resolve(world, args[0]) if args else _selection(world, field, world.char_guid)
        view = _snapshot(world, field, source)
        if view["status"] != "observed":
            result = {"status": view["status"], "request_sent": False, "requested_guid": None}
        else:
            result = select(world, field, int(view["target"]["guid"]))
        result["source_guid"] = view["source_guid"]
    else:
        guid = 0 if args[0].casefold() in ("clear", "0") else resolve(world, args[0])
        result = select(world, field, guid)
    current = _selection(world, field, world.char_guid)
    emit_data(world, "target_result", dict(result, command=command, target=_describe(world, field, current)))
