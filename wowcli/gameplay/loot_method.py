"""Inspect the active roster's loot rules and confirm leader changes."""

from wowcli.gameplay import master_loot
from wowcli.gameplay.item_info import QUALITY
from wowcli.session import emit_data


METHODS = ("freeforall", "roundrobin", "master", "group", "needbeforegreed")
USAGE = "loot-method [status|freeforall|roundrobin|group|needbeforegreed|master NAME_OR_GUID] [threshold=QUALITY]"


def _parse(args):
    if not args or args == ["status"]:
        return None
    threshold = None
    if args[-1].startswith("threshold="):
        value = args[-1].split("=", 1)[1].lower()
        if value in QUALITY:
            threshold = QUALITY.index(value)
        elif value in {str(i) for i in range(len(QUALITY))}:
            threshold = int(value)
        else:
            raise ValueError("threshold must be a quality name or an ID from 0 to 7")
        args = args[:-1]
    if not args:
        return None, None, threshold
    method = args[0].lower()
    if method not in METHODS or len(args) != (2 if method == "master" else 1):
        raise ValueError(USAGE)
    if method == "master" and "=" in args[1]:
        raise ValueError(USAGE)
    return METHODS.index(method), args[1] if method == "master" else None, threshold


def _settings(method, threshold, master, names):
    return {"method_id": method, "method": METHODS[method] if method in range(len(METHODS)) else None,
            "threshold_id": threshold, "threshold": QUALITY[threshold] if threshold in range(len(QUALITY)) else None,
            "master_guid": master, "master_name": names.get(master)}


def _current(world):
    group = world.party.group
    if not group:
        return None
    master, names = master_loot.roster(world)
    return _settings(group["loot_method"], group["loot_threshold"], master, names)


def execute(world, args):
    options = _parse(args)
    group = world.party.group
    requested = None

    def report(status, sent=False):
        active = world.party.group
        emit_data(world, "loot_method", {"status": status, "request_sent": sent,
                  "group_guid": active["guid"] if active else None, "current": _current(world),
                  "requested": requested})

    if not group:
        return report("not_grouped")
    if options is None:
        return report("observed")
    if group["leader_guid"] != str(world.char_guid):
        return report("not_leader")

    method, who, threshold = options
    existing, names = master_loot.roster(world)
    master = None
    if method is None:
        method, master = group["loot_method"], existing
    if threshold is None:
        threshold = group["loot_threshold"]
    if method not in range(len(METHODS)) or threshold not in range(len(QUALITY)):
        return report("settings_unknown")
    if who is not None:
        master = next((guid for guid, name in names.items()
                       if who == guid or name.casefold() == who.casefold()), None)
    if method == master_loot.MASTER_METHOD and master not in names:
        return report("unknown_member")
    requested = _settings(method, threshold, master, names)

    def matches():
        active = world.party.group
        return (active["loot_method"] == method and active["loot_threshold"] == threshold
                and (method != master_loot.MASTER_METHOD or active["looter_guid"] == master))

    def changed_group():
        active = world.party.group
        return not active or active["guid"] != group["guid"]

    if matches():
        return report("unchanged")
    world.group_loot_method(method, int(master or 0), threshold)
    world.play._wait(lambda: changed_group() or (world.party.group is not group and matches()), 5.0)
    if changed_group():
        return report("group_changed", True)
    confirmed = world.party.group is not group and matches()
    return report("changed" if confirmed else "unconfirmed", True)
