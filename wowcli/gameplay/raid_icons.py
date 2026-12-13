"""Track raid target icons by party on the 5.4.8 realm."""

from wowcli.session import emit_data


SYMBOLS = ("star", "circle", "diamond", "triangle", "moon", "square", "cross", "skull")


def _symbol(token):
    key = token.casefold()
    if key in SYMBOLS:
        return SYMBOLS.index(key)
    if len(key) == 1 and key in "01234567":
        return int(key)
    raise ValueError("choose a target icon from 0 to 7 or " + ", ".join(SYMBOLS))


def _describe(symbol, guid, group):
    member = next((m for m in group["members"] if m["guid"] == guid), None)
    return {"index": symbol, "icon": SYMBOLS[symbol], "target_guid": guid,
            "member": member["name"] if member else None}


class Icons:
    def __init__(self):
        self.targets = {}
        self.complete = False
        self.changes = {}
        self.lists = 0

    def replace(self, targets):
        self.targets = targets
        self.complete = True
        self.lists += 1

    def update(self, world, group, symbol, target, who):
        if target:
            self.targets[symbol] = target
        else:
            self.targets.pop(symbol, None)
        self.changes[symbol] = (target, who)
        emit_data(world, "group_icon_changed", dict(_describe(symbol, target, group),
                                                   group_guid=group["guid"], changed_by=who))

    def snapshot(self, group):
        return {"complete": self.complete, "icons": [_describe(i, g, group) for i, g in sorted(self.targets.items())]}


def refresh(world, *, roster=True):
    party = world.party
    group = party.group
    if not group:
        return "not_grouped"
    icons = party.icons_for(group)
    before = icons.lists
    # A direct icon list always returns party 0. Ask for a group update
    # when querying the second party so the realm echoes the correct slot.
    if roster or group["slot"] == 1:
        world.send_packet(0x178A, bytes([group["slot"]]))
    else:
        world.group_raid_icon(0xFF)

    def outcome():
        if not party.group or party.group["guid"] != group["guid"]:
            return "group_changed"
        if icons.lists > before and (not roster or party.group is not group):
            return "refreshed"
        return None

    world.play._wait(outcome, 4.0)
    if result := outcome():
        return result
    if roster and (icons.lists > before or party.group is not group):
        return "partial"
    return "unconfirmed"


def _change(world, group, symbol, target):
    party = world.party
    who = str(world.char_guid)
    actor = next((m for m in group["members"] if m["guid"] == who), None)
    if group["leader_guid"] != who and not (actor and actor["flags"] & 1):
        return "not_leader_or_assistant"
    icons = party.icons_for(group)
    previous = icons.changes.get(symbol)
    world.group_raid_icon(symbol, int(target or 0), group["slot"])

    def outcome():
        if not party.group or party.group["guid"] != group["guid"]:
            return "group_changed"
        change = icons.changes.get(symbol)
        if change is not previous and change == (target, who):
            return "marked" if target else "cleared"
        return None

    world.play._wait(outcome, 4.0)
    return outcome() or "unconfirmed"


def execute(world, args):
    group = world.party.group
    if not group:
        return {"status": "not_grouped"}
    if args == ["list"]:
        return {"status": refresh(world, roster=False)}
    if len(args) != 2:
        raise ValueError("usage: icon list | icon ICON NAME_OR_GUID | icon clear ICON")
    if args[0].lower() == "clear":
        symbol, target = _symbol(args[1]), None
    else:
        symbol = _symbol(args[0])
        key = args[1]
        guid = world.resolve_target(key)
        if not guid or not 0 < guid < 1 << 64 or key.startswith("-") or (key.isdecimal() and int(key) == 0):
            raise ValueError("choose a group member or a nonzero target GUID")
        target = str(guid)
    return dict(_describe(symbol, target, group), status=_change(world, group, symbol, target))
